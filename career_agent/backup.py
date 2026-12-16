"""Password-protected local exports. Decryption never runs the SQL dump."""
import argparse
import getpass
import os
from pathlib import Path

from .config import UserError, atomic_write, outside_repository

HEADER = b"career-backup-v1\x00"


def _cipher(password, salt):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    key = Scrypt(salt=salt, length=32, n=2**16, r=8, p=1).derive(password.encode())
    return AESGCM(key)


def encrypt(data, password):
    if len(password.strip()) < 14:
        raise UserError("Choose a passphrase of at least 14 characters.")
    salt, nonce = os.urandom(16), os.urandom(12)
    return HEADER + salt + nonce + _cipher(password, salt).encrypt(nonce, data, HEADER)


def decrypt(data, password):
    from cryptography.exceptions import InvalidTag

    offset = len(HEADER)
    if not data.startswith(HEADER) or len(data) < offset + 44:
        raise UserError("Invalid backup format.")
    try:
        return _cipher(password, data[offset:offset+16]).decrypt(
            data[offset+16:offset+28], data[offset+28:], HEADER)
    except InvalidTag:
        raise UserError("Wrong passphrase or damaged backup.") from None


def main():
    parser = argparse.ArgumentParser(description="Decrypt a backup into a new PRIVATE plaintext JSON file.")
    parser.add_argument("backup", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        target = outside_repository(args.output)
        plain = decrypt(args.backup.read_bytes(), getpass.getpass("Passphrase: "))
        atomic_write(target, plain.decode(), overwrite=False)
    except UserError as exc:
        parser.error(str(exc))
    except (OSError, UnicodeError):
        parser.error("Cannot read or write private data.")


if __name__ == "__main__":
    main()
