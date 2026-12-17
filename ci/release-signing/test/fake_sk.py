#!/usr/bin/env python3
"""Software stand-in for a FIDO key, for tests only.

Lets the test suite produce "sk-ssh-ed25519" signatures without hardware, with
any flags it likes. It also shows why enrolment needs attestation: nothing in
the key format itself proves a real YubiKey was involved.

  fake_sk.py keygen <keyfile> [flags-hex] [credProtect] [firmware-hex] [pin] [application]
                                              write key, print public key line;
                                              credProtect 3 (default) is what
                                              ssh-keygen -O verify-required sets,
                                              0 leaves the extension out;
                                              firmware (default 050700) goes in
                                              the attestation certificate, and
                                              "" leaves it out; pin 0 attests that
                                              the key was made without the PIN;
                                              application is ssh:weaviate-release
                                              by default
  fake_sk.py -Y sign -n <ns> -f <keyfile> <file>
                                              drop-in for git's gpg.ssh.program
  fake_sk.py ca <prefix>                      write a test CA, <prefix>.key/.pem
  fake_sk.py attest <keyfile> <ca-prefix> <challenge-file> <out> [<other-keyfile>]
                                              write an ssh-sk-attest-v01 file as
                                              ssh-keygen -O write-attestation does;
                                              with <other-keyfile>, put that key in
                                              the authenticator data after signing
"""

import base64
import datetime
import hashlib
import json
import os
import struct
import sys
import textwrap

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

KEY_TYPE = b"sk-ssh-ed25519@openssh.com"
FIRMWARE_OID = x509.ObjectIdentifier("1.3.6.1.4.1.41482.13.1")


def s(b):
    return struct.pack(">I", len(b)) + b


def load(path):
    with open(path) as f:
        k = json.load(f)
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(k["seed"])), k


def pub_blob(priv, application):
    raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return s(KEY_TYPE) + s(raw) + s(application.encode())


def keygen(path, flags, cred_protect, firmware, pin, application):
    seed = os.urandom(32)
    key = {
        "seed": seed.hex(),
        "flags": flags,
        "credProtect": cred_protect,
        "firmware": firmware,
        "pin": pin,
        "application": application,
    }
    with open(path, "w") as f:
        json.dump(key, f)
    priv = Ed25519PrivateKey.from_private_bytes(seed)
    print(f"{KEY_TYPE.decode()} {base64.b64encode(pub_blob(priv, application)).decode()}")


def sign(keyfile, namespace, target):
    priv, k = load(keyfile)
    flags = k["flags"]
    with open(target, "rb") as f:
        message = f.read()
    hash_alg = b"sha512"
    signed_data = (
        b"SSHSIG" + s(namespace) + s(b"") + s(hash_alg) + s(hashlib.sha512(message).digest())
    )
    counter = 1
    # What a FIDO authenticator signs: rpIdHash || flags || counter || msgHash
    authenticator_input = (
        hashlib.sha256(k["application"].encode()).digest()
        + bytes([flags])
        + struct.pack(">I", counter)
        + hashlib.sha256(signed_data).digest()
    )
    raw_sig = priv.sign(authenticator_input)
    sig_blob = s(KEY_TYPE) + s(raw_sig) + bytes([flags]) + struct.pack(">I", counter)
    envelope = (
        b"SSHSIG"
        + struct.pack(">I", 1)
        + s(pub_blob(priv, k["application"]))
        + s(namespace)
        + s(b"")
        + s(hash_alg)
        + s(sig_blob)
    )
    body = "\n".join(textwrap.wrap(base64.b64encode(envelope).decode(), 70))
    with open(target + ".sig", "w") as f:
        f.write(f"-----BEGIN SSH SIGNATURE-----\n{body}\n-----END SSH SIGNATURE-----\n")


def make_cert(subject_cn, issuer, public_key, signing_key, is_ca, firmware=b""):
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject_cn)]))
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
    )
    if is_ca:
        builder = builder.add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
    if firmware:
        octets = bytes([0x04, len(firmware)]) + firmware
        builder = builder.add_extension(x509.UnrecognizedExtension(FIRMWARE_OID, octets), False)
    return builder.sign(signing_key, hashes.SHA256())


def ca(prefix):
    # RSA like Yubico's CAs. Every test CA has the same name, so a certificate
    # from another one fails on its signature, not on its issuer name.
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test FIDO CA")])
    with open(prefix + ".key", "wb") as f:
        f.write(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
    with open(prefix + ".pem", "wb") as f:
        cert = make_cert("Test FIDO CA", name, key.public_key(), key, True)
        f.write(cert.public_bytes(serialization.Encoding.PEM))


def authenticator_data(keyfile):
    priv, k = load(keyfile)
    raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    # COSE_Key {1: 1 (OKP), 3: -8 (EdDSA), -1: 6 (Ed25519), -2: <32-byte key>}
    cose = bytes([0xA4, 0x01, 0x01, 0x03, 0x27, 0x20, 0x06, 0x21, 0x58, 0x20]) + raw
    cred_id = hashlib.sha256(raw).digest()
    # CBOR {"credProtect": <n>}
    ext = b"\xa1\x6bcredProtect" + bytes([k["credProtect"]]) if k["credProtect"] else b""
    # User present, PIN entered, attested data, extensions.
    flags = 0x41 | (0x04 if k["pin"] else 0) | (0x80 if ext else 0)
    # rpIdHash || flags || counter || aaguid || credential || extensions
    return (
        hashlib.sha256(k["application"].encode()).digest()
        + bytes([flags])
        + struct.pack(">I", 0)
        + bytes(16)
        + struct.pack(">H", len(cred_id))
        + cred_id
        + cose
        + ext
    )


def attest(keyfile, ca_prefix, challenge_file, out, other_keyfile=None):
    with open(ca_prefix + ".key", "rb") as f:
        ca_key = serialization.load_pem_private_key(f.read(), None)
    with open(ca_prefix + ".pem", "rb") as f:
        ca_cert = x509.load_pem_x509_certificate(f.read())
    with open(challenge_file, "rb") as f:
        challenge = f.read()
    leaf = ec.generate_private_key(ec.SECP256R1())
    firmware = bytes.fromhex(load(keyfile)[1]["firmware"])
    cert = make_cert("Test FIDO EE", ca_cert.subject, leaf.public_key(), ca_key, False, firmware)
    signed = authenticator_data(keyfile)
    # Packed attestation, as libfido2 asks for: sign authData || SHA-256(challenge).
    sig = leaf.sign(signed + hashlib.sha256(challenge).digest(), ec.ECDSA(hashes.SHA256()))
    shown = authenticator_data(other_keyfile) if other_keyfile else signed
    with open(out, "wb") as f:
        f.write(
            s(b"ssh-sk-attest-v01")
            + s(cert.public_bytes(serialization.Encoding.DER))
            + s(sig)
            + s(bytes([0x58, len(shown)]) + shown)  # CBOR byte string, under 256 bytes
            + struct.pack(">I", 0)
            + s(b"")
        )


def main():
    a = sys.argv[1:]
    if a and a[0] == "keygen":
        defaults = ["01", "3", "050700", "1", "ssh:weaviate-release"]
        flags, cred_protect, firmware, pin, application = a[2:] + defaults[len(a) - 2 :]
        keygen(a[1], int(flags, 16), int(cred_protect), firmware, pin == "1", application)
    elif a and a[0] == "ca":
        ca(a[1])
    elif a and a[0] == "attest" and len(a) in (5, 6):
        attest(*a[1:])
    elif "-Y" in a and a[a.index("-Y") + 1] == "sign":
        sign(a[a.index("-f") + 1], a[a.index("-n") + 1].encode(), a[-1])
    else:
        sys.exit(f"fake_sk: unsupported invocation: {a}")


if __name__ == "__main__":
    main()
