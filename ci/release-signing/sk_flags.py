#!/usr/bin/env python3
"""Read the FIDO flags out of the SSH signature on a git tag.

Usage: git cat-file tag <tag> | sk_flags.py [--require-uv]

Exits non-zero unless the tag carries exactly one signature, made by a FIDO
("sk-") key with the user-presence (touch) flag set. With --require-uv it also
demands the user-verification (PIN) flag.

The flags byte is part of what the authenticator signs, so it can be trusted
ONLY AFTER `git verify-tag` has accepted the same signature. This script does no
cryptographic verification itself.
"""

import base64
import struct
import sys

SK_TYPES = {
    "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com",
    "webauthn-sk-ecdsa-sha2-nistp256@openssh.com",
}
FLAG_UP = 0x01  # user present (touch)
FLAG_UV = 0x04  # user verified (PIN / biometric)
BEGIN, END = "-----BEGIN SSH SIGNATURE-----", "-----END SSH SIGNATURE-----"


def die(msg):
    print(f"sk_flags: {msg}", file=sys.stderr)
    sys.exit(1)


class Reader:
    def __init__(self, buf):
        self.buf, self.pos = buf, 0

    def take(self, n):
        if self.pos + n > len(self.buf):
            die("truncated signature")
        out = self.buf[self.pos : self.pos + n]
        self.pos += n
        return out

    def u32(self):
        return struct.unpack(">I", self.take(4))[0]

    def string(self):
        return self.take(self.u32())


def signature_block(text):
    # git verifies the LAST line that starts a signature. With a second block,
    # e.g. a touched signature from another tag pasted into the message, this
    # script could read different flags from the ones git verified.
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("-----BEGIN ")]
    if len(starts) != 1:
        die(f"tag must carry exactly one signature block, found {len(starts)}")
    if lines[starts[0]] != BEGIN:
        die("tag signature is not an SSH signature")
    body = lines[starts[0] + 1 :]
    if END not in body:
        die("unterminated SSH signature")
    return base64.b64decode("".join(body[: body.index(END)]))


def main():
    require_uv = "--require-uv" in sys.argv[1:]
    r = Reader(signature_block(sys.stdin.read()))
    if r.take(6) != b"SSHSIG":
        die("not an SSHSIG blob")
    r.u32()  # version
    r.string()  # public key
    r.string()  # namespace
    r.string()  # reserved
    r.string()  # hash algorithm
    sig = Reader(r.string())  # signature

    sig_type = sig.string().decode()
    if sig_type not in SK_TYPES:
        die(f"signature type {sig_type} is not a FIDO key signature")
    sig.string()  # raw signature
    flags = sig.take(1)[0]
    counter = sig.u32()

    print(
        f"type={sig_type} flags=0x{flags:02x} counter={counter} "
        f"touch={'yes' if flags & FLAG_UP else 'no'} "
        f"pin={'yes' if flags & FLAG_UV else 'no'}"
    )
    if not flags & FLAG_UP:
        die("signature was made without a touch (user-presence flag not set)")
    if require_uv and not flags & FLAG_UV:
        die("signature was made without PIN verification (user-verification flag not set)")


if __name__ == "__main__":
    main()
