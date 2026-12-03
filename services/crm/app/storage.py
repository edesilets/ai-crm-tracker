"""Saves property photos as files under PHOTO_DIR/property-<id>/."""

import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

from PIL import Image, UnidentifiedImageError

from .config import LOCAL_TIMEZONE, MAX_PHOTO_BYTES, PHOTO_DIR

# Pillow format name -> (file extension, content type)
ALLOWED_FORMATS = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "WEBP": (".webp", "image/webp"),
    "GIF": (".gif", "image/gif"),
    "TIFF": (".tif", "image/tiff"),
}
_EXIF_IFD = 0x8769
_DATETIME_ORIGINAL = 0x9003
_DATETIME = 0x0132


class PhotoError(ValueError):
    pass


@dataclass
class SavedPhoto:
    relative_path: str
    content_type: str
    size_bytes: int
    taken_at: datetime | None


def _taken_at(img: Image.Image) -> datetime | None:
    """Date the photo was taken, from camera metadata (local time)."""
    try:
        exif = img.getexif()
        raw = exif.get_ifd(_EXIF_IFD).get(_DATETIME_ORIGINAL) or exif.get(_DATETIME)
        if not raw:
            return None
        return datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S").replace(
            tzinfo=LOCAL_TIMEZONE
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def save_photo(property_id: int, upload: BinaryIO) -> SavedPhoto:
    """Check the upload is an image and store it. Returns where it went."""
    folder = PHOTO_DIR / f"property-{property_id}"
    folder.mkdir(parents=True, exist_ok=True)

    # Copy to a temp file in the same folder (so the final rename is atomic),
    # enforcing the size limit as we go.
    fd, tmp_name = tempfile.mkstemp(dir=folder, prefix=".upload-")
    tmp = Path(tmp_name)
    try:
        size = 0
        with os.fdopen(fd, "wb") as out:
            while chunk := upload.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_PHOTO_BYTES:
                    raise PhotoError(
                        f"Photo is larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MB"
                    )
                out.write(chunk)
        if size == 0:
            raise PhotoError("Empty file")

        try:
            with Image.open(tmp) as img:
                img.verify()  # must run straight after open; the image is then unusable
            with Image.open(tmp) as img:
                fmt = img.format
                taken_at = _taken_at(img)
        except (UnidentifiedImageError, OSError, SyntaxError) as exc:
            raise PhotoError("File is not a readable image") from exc
        if fmt not in ALLOWED_FORMATS:
            raise PhotoError(f"Unsupported image format: {fmt}")

        ext, content_type = ALLOWED_FORMATS[fmt]
        final = folder / f"{uuid.uuid4().hex}{ext}"
        tmp.rename(final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    return SavedPhoto(
        relative_path=final.relative_to(PHOTO_DIR).as_posix(),
        content_type=content_type,
        size_bytes=size,
        taken_at=taken_at,
    )


def photo_path(relative_path: str) -> Path:
    path = (PHOTO_DIR / relative_path).resolve()
    if not path.is_relative_to(PHOTO_DIR.resolve()):
        raise PhotoError("Invalid photo path")
    return path


def delete_photo(relative_path: str) -> None:
    photo_path(relative_path).unlink(missing_ok=True)
