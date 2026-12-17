#!/usr/bin/env python3
"""Exit non-zero unless a YubiKey attestation proves every allowed_signers key.

Usage: check-attestations.py <allowed_signers> <attestations-dir> [--cas <pem>]

A key passes only if some <attestations-dir>/*.attest file, written by
`ssh-keygen -O resident -O verify-required
-O challenge=<attestations-dir>/challenge -O write-attestation=...` when the key
was generated, meets all of these:
  - its certificate was issued by a CA in --cas (default: yubico-fido-cas.pem
    next to this script);
  - that certificate names YubiKey firmware 5.7.0 or later;
  - that certificate's key signed the authenticator data together with the
    SHA-256 of the challenge file, as OpenSSH asks the YubiKey to;
  - the authenticator data holds the key's public key and application;
  - that application is ssh:weaviate-release;
  - it shows that the YubiKey's PIN was entered when the key was generated;
  - it also holds credProtect 3, so the YubiKey never signs without its PIN.
Every .attest file must prove some key, so removing a key means removing its
file too, and adding the key back needs the file back in the same diff. The
directory may hold only these files and challenge, so none can escape that rule.

Without this, a software key can pose as a FIDO key; see test/fake_sk.py.
"""

import base64
import hashlib
import os
import re
import struct
import sys

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

ED25519 = b"sk-ssh-ed25519@openssh.com"
ECDSA = b"sk-ecdsa-sha2-nistp256@openssh.com"
# COSE_Key fields each key type must carry: kty, alg and crv.
COSE_TYPE = {ED25519: {1: 1, 3: -8, -1: 6}, ECDSA: {1: 2, 3: -7, -1: 1}}
# With a website's domain here instead, a passkey prompt on that site could get
# the key to sign a tag. Browsers let no site use an application like this one.
APPLICATION = b"ssh:weaviate-release"
FLAG_UV = 0x04  # user verified (PIN / biometric)
FLAG_AT = 0x40  # authenticator data holds attested credential data
FLAG_ED = 0x80  # authenticator data holds extensions
CURVE_HASH = {"secp256r1": hashes.SHA256, "secp384r1": hashes.SHA384}
FIRMWARE_OID = x509.ObjectIdentifier("1.3.6.1.4.1.41482.13.1")
# Older YubiKeys can leak their attestation key to someone who holds one, and
# that key could then attest a software key (Yubico advisory YSA-2024-03).
MIN_FIRMWARE = (5, 7, 0)


class Reject(Exception):
    pass


class Reader:
    def __init__(self, buf):
        self.buf, self.pos = buf, 0

    def take(self, n):
        if self.pos + n > len(self.buf):
            raise Reject("truncated")
        out = self.buf[self.pos : self.pos + n]
        self.pos += n
        return out

    def u32(self):
        return struct.unpack(">I", self.take(4))[0]

    def string(self):
        return self.take(self.u32())

    def end(self):
        if self.pos != len(self.buf):
            raise Reject("trailing bytes")


def cbor(buf, pos):
    """Decode the CBOR item at pos, return (value, next pos). Enough for a COSE key."""
    if pos >= len(buf):
        raise Reject("truncated CBOR")
    major, info = buf[pos] >> 5, buf[pos] & 0x1F
    pos += 1
    if info < 24:
        n = info
    elif info <= 27:
        size = 1 << (info - 24)
        if pos + size > len(buf):
            raise Reject("truncated CBOR")
        n, pos = int.from_bytes(buf[pos : pos + size], "big"), pos + size
    else:
        raise Reject("indefinite-length CBOR")
    if major == 0:
        return n, pos
    if major == 1:
        return -1 - n, pos
    if major in (2, 3):
        if pos + n > len(buf):
            raise Reject("truncated CBOR")
        value = bytes(buf[pos : pos + n])
        return (value if major == 2 else value.decode("utf-8", "replace")), pos + n
    if major == 4:
        items = []
        for _ in range(n):
            item, pos = cbor(buf, pos)
            items.append(item)
        return items, pos
    if major == 5:
        out = {}
        for _ in range(n):
            key, pos = cbor(buf, pos)
            if not isinstance(key, (int, str)) or key in out:
                raise Reject("CBOR map with a bad or repeated key")
            out[key], pos = cbor(buf, pos)
        return out, pos
    raise Reject(f"unexpected CBOR major type {major}")


def parse_ssh_key(blob):
    """Return (type, public key bytes as COSE holds them, application)."""
    r = Reader(blob)
    key_type = r.string()
    if key_type == ED25519:
        point = r.string()
    elif key_type == ECDSA:
        if r.string() != b"nistp256":
            raise Reject("ecdsa-sk key is not on nistp256")
        point = r.string()
    else:
        raise Reject(f"{key_type!r} is not a FIDO key type")
    application = r.string()
    r.end()
    return key_type, point, application


def cose_point(cose, key_type):
    if not isinstance(cose, dict) or any(cose.get(k) != v for k, v in COSE_TYPE[key_type].items()):
        return None
    if key_type == ED25519:
        return cose.get(-2)
    x, y = cose.get(-2), cose.get(-3)
    return b"\x04" + x + y if isinstance(x, bytes) and isinstance(y, bytes) else None


def check_firmware(cert):
    try:
        value = cert.extensions.get_extension_for_oid(FIRMWARE_OID).value.value
    except x509.ExtensionNotFound:
        raise Reject("certificate names no YubiKey firmware version") from None
    # A DER octet string of three bytes: major, minor, patch.
    if len(value) != 5 or value[:2] != b"\x04\x03":
        raise Reject(f"certificate has an unreadable firmware version {value.hex()}")
    firmware = tuple(value[2:])
    if firmware < MIN_FIRMWARE:
        found, floor = (".".join(map(str, v)) for v in (firmware, MIN_FIRMWARE))
        raise Reject(f"YubiKey firmware {found} is older than {floor}; use a newer YubiKey")


def read_attestation(path, cas, challenge):
    """Verify one .attest file, return (rpIdHash, COSE public key) it attests."""
    with open(path, "rb") as f:
        r = Reader(f.read())
    version = r.string()
    if version != b"ssh-sk-attest-v01":
        raise Reject(f"format {version!r}; generate the key with OpenSSH 8.7 or later")
    cert_der, signature, wrapped = r.string(), r.string(), r.string()
    r.u32()  # reserved flags
    r.string()  # reserved
    r.end()

    try:
        cert = x509.load_der_x509_certificate(cert_der)
    except ValueError as e:
        raise Reject(f"unreadable certificate: {e}") from None
    for ca in cas:
        try:
            cert.verify_directly_issued_by(ca)
            break
        except (ValueError, TypeError, InvalidSignature):
            continue
    else:
        raise Reject(
            f"certificate not issued by a Yubico FIDO CA (issuer {cert.issuer.rfc4514_string()})"
        )
    check_firmware(cert)

    auth_data, end = cbor(wrapped, 0)
    if not isinstance(auth_data, bytes) or end != len(wrapped):
        raise Reject("authenticator data is not one CBOR byte string")
    key = cert.public_key()
    if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name not in CURVE_HASH:
        raise Reject("attestation certificate key is not P-256 or P-384")
    try:
        key.verify(
            signature,
            auth_data + hashlib.sha256(challenge).digest(),
            ec.ECDSA(CURVE_HASH[key.curve.name]()),
        )
    except InvalidSignature:
        # OpenSSH 8.4 to 8.6 sign the raw challenge, not its SHA-256.
        raise Reject(
            "signature does not cover this authenticator data and challenge; "
            "was the key generated with OpenSSH 8.7 or later and "
            "-O challenge=<attestations-dir>/challenge?"
        ) from None

    # rpIdHash(32) flags(1) signCount(4) aaguid(16) credIdLen(2) credId COSE_Key extensions
    if len(auth_data) < 55 or not auth_data[32] & FLAG_AT:
        raise Reject("authenticator data holds no credential")
    (cred_id_len,) = struct.unpack(">H", auth_data[53:55])
    cose, pos = cbor(auth_data, 55 + cred_id_len)
    # Whoever finds a YubiKey that has no PIN can set one and then sign, so the PIN
    # must be older than the key. Only a reset removes a PIN, and it destroys the key.
    if not auth_data[32] & FLAG_UV:
        raise Reject(
            "the key was made without the YubiKey's PIN; set one, then generate "
            "the key again with -O resident"
        )
    extensions = cbor(auth_data, pos)[0] if auth_data[32] & FLAG_ED else None
    if not isinstance(extensions, dict) or extensions.get("credProtect") != 3:
        raise Reject("credProtect is not 3; generate the key with -O verify-required")
    return auth_data[:32], cose


def main():
    args = sys.argv[1:]
    cas_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yubico-fido-cas.pem")
    if len(args) == 4 and args[2] == "--cas":
        cas_path = args[3]
    elif len(args) != 2:
        sys.exit("usage: check-attestations.py <allowed_signers> <attestations-dir> [--cas <pem>]")
    allowed, attest_dir = args[:2]

    try:
        with open(cas_path, "rb") as f:
            cas = x509.load_pem_x509_certificates(f.read())
        with open(os.path.join(attest_dir, "challenge"), "rb") as f:
            challenge = f.read()
    except OSError as e:
        sys.exit(f"REJECTED: {e}")

    errors, attested, used = [], [], set()
    for entry in sorted(os.scandir(attest_dir), key=lambda e: e.name):
        regular = entry.is_file(follow_symlinks=False)
        if regular and entry.name == "challenge":
            continue
        if not regular or not entry.name.endswith(".attest"):
            errors.append(f"{entry.name!r} is neither challenge nor a regular *.attest file")
            continue
        try:
            attested.append((entry.name, *read_attestation(entry.path, cas, challenge)))
        except Reject as e:
            errors.append(f"{entry.name}: {e}")

    keys = 0
    with open(allowed, "rb") as f:
        for n, raw in enumerate(f, 1):
            # check-allowlist.sh says why.
            if re.search(rb"[^\n -~]", raw):
                errors.append(f"allowlist line {n}: holds bytes other than printable ASCII")
                continue
            line = raw.decode("ascii").strip()
            if not line or line.startswith("#"):
                continue
            fields = line.split(" ")
            try:
                if len(fields) != 5:
                    raise Reject("not '<email> namespaces=\"git\" <type> <key> github:<login>'")
                key_type, point, application = parse_ssh_key(
                    base64.b64decode(fields[3], validate=True)
                )
                if fields[2].encode() != key_type:
                    raise Reject("key type label does not match the key")
                if application != APPLICATION:
                    raise Reject(
                        f"the key's application is {application.decode('ascii', 'replace')!r}; "
                        f"generate the key with -O application={APPLICATION.decode()}"
                    )
            except (Reject, ValueError) as e:
                errors.append(f"allowlist line {n}: {e}")
                continue
            keys += 1
            rp_id_hash = hashlib.sha256(application).digest()
            proofs = {
                name
                for name, rp, cose in attested
                if rp == rp_id_hash and cose_point(cose, key_type) == point
            }
            if not proofs:
                errors.append(
                    f"allowlist line {n} ({fields[0]}): no attestation in {attest_dir} "
                    "proves this key was generated on a YubiKey"
                )
            used |= proofs

    for name, _, _ in attested:
        if name not in used:
            errors.append(f"{name}: proves no key in {allowed}; delete it with its key")

    for e in errors:
        print(f"REJECTED: {e}", file=sys.stderr)
    if errors:
        sys.exit(1)
    print(f"attestations OK: {keys} keys in {allowed}")


if __name__ == "__main__":
    main()
