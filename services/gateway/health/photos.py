"""Progress photo files: checked, stripped of metadata (a phone photo's EXIF can hold where it was
taken), encrypted, and written under PHOTO_DIR with a random name. The database row
(HealthPhoto) says whose it is.

The app should shrink photos before uploading (about 1 MB): big writes to the Pi's SD card make
Zigbee drop out. MAX_BYTES is the hard limit.
"""
import os
import secrets
import time
from pathlib import Path

from health.crypto import decrypt_bytes, encrypt_bytes

PHOTO_DIR = Path(os.getenv("HEALTH_PHOTO_DIR", "/app/data/health_photos"))
MAX_BYTES = 4 * 1024 * 1024

_JPEG_DROP = set(range(0xE1, 0xF0)) | {0xFE}  # APP1-APP15 (EXIF, XMP, ...) and comments; APP0 (JFIF) stays
_PNG_DROP = {b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"tIME"}


class PhotoError(ValueError):
    pass


def sniff(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    raise PhotoError("Only JPEG and PNG photos are supported.")


def _strip_jpeg(data: bytes) -> bytes:
    out = bytearray(data[:2])
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            raise PhotoError("That JPEG looks damaged.")
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker == 0xDA:  # start of scan: the image data runs to the end
            out += data[i:]
            return bytes(out)
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:  # markers without a length
            out += data[i:i + 2]
            i += 2
            continue
        length = int.from_bytes(data[i + 2:i + 4], "big")
        if length < 2 or i + 2 + length > len(data):
            raise PhotoError("That JPEG looks damaged.")
        if marker not in _JPEG_DROP:
            out += data[i:i + 2 + length]
        i += 2 + length
    raise PhotoError("That JPEG looks damaged.")


def _strip_png(data: bytes) -> bytes:
    out = bytearray(data[:8])
    i = 8
    while i + 12 <= len(data):
        length = int.from_bytes(data[i:i + 4], "big")
        kind = data[i + 4:i + 8]
        end = i + 12 + length
        if end > len(data):
            raise PhotoError("That PNG looks damaged.")
        if kind not in _PNG_DROP:
            out += data[i:end]
        i = end
        if kind == b"IEND":
            return bytes(out)
    raise PhotoError("That PNG looks damaged.")


def clean(data: bytes) -> tuple[bytes, str]:
    """(image without metadata, content type). Raises PhotoError."""
    if not data:
        raise PhotoError("The photo is empty.")
    if len(data) > MAX_BYTES:
        raise PhotoError(f"Photos can be up to {MAX_BYTES // (1024 * 1024)} MB.")
    kind = sniff(data)
    return (_strip_jpeg(data) if kind == "image/jpeg" else _strip_png(data)), kind


def save(data: bytes) -> str:
    """Encrypt and write; returns the new file name."""
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16) + ".bin"
    tmp = PHOTO_DIR / (name + ".tmp")
    tmp.write_bytes(encrypt_bytes(data))
    tmp.replace(PHOTO_DIR / name)
    return name


def load(name: str) -> bytes:
    return decrypt_bytes((PHOTO_DIR / name).read_bytes())


def remove(name: str) -> None:
    try:
        (PHOTO_DIR / name).unlink()
    except FileNotFoundError:
        pass


def sweep(known: set[str], min_age_s: int = 3600) -> int:
    """Delete files no row refers to (an account was deleted, a save failed halfway). Files newer
    than min_age_s are left alone, so an upload in progress isn't removed. Returns how many."""
    if not PHOTO_DIR.is_dir():
        return 0
    cutoff = time.time() - min_age_s
    removed = 0
    for path in PHOTO_DIR.iterdir():
        if path.is_file() and path.name not in known and path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
            removed += 1
    return removed
