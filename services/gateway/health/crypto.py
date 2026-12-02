"""Encryption for journal text and progress photos.

The key is derived from JWT_SECRET_KEY (like the stored integration secrets, but a separate key),
so a copy of the database or the photo folder alone can't be read. Anyone with the Pi's .env can
decrypt them: it keeps them out of casual reach, it doesn't hide them from the Pi's owner.
Rotating JWT_SECRET_KEY makes existing journals and photos unreadable.
"""
import base64
import hashlib

from cryptography.fernet import Fernet

from shared.security import JWT_SECRET_KEY

_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"smart-home-os health v1:" + JWT_SECRET_KEY.encode()).digest()))


def encrypt_text(text: str) -> str:
    return _fernet.encrypt(text.encode()).decode()


def decrypt_text(token: str) -> str:
    return _fernet.decrypt(token.encode()).decode()


def encrypt_bytes(data: bytes) -> bytes:
    return _fernet.encrypt(data)


def decrypt_bytes(data: bytes) -> bytes:
    return _fernet.decrypt(data)
