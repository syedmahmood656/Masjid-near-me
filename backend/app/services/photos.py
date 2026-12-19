"""Validating, normalising and storing uploaded masjid photos."""
import io
import secrets
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import Settings

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_PIXELS = 40_000_000  # decompression-bomb guard, checked before the image is decoded
PHOTO_URL_PREFIX = "/uploads/masjids/"

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class InvalidPhoto(ValueError):
    """The upload is not an acceptable image."""


def normalise_image(data: bytes, max_dimension: int) -> bytes:
    """Decode, fix orientation, downscale and re-encode as JPEG.

    Re-encoding drops all metadata (including any GPS position in EXIF) and anything that is not pixels.
    """
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.format not in ALLOWED_FORMATS:
                raise InvalidPhoto("Only JPEG, PNG or WebP images are accepted.")
            if probe.width * probe.height > MAX_PIXELS:
                raise InvalidPhoto("That image is too large in pixels.")
            image = ImageOps.exif_transpose(probe)
            image.load()
    except InvalidPhoto:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError, ValueError):
        raise InvalidPhoto("That file is not a readable JPEG, PNG or WebP image.") from None

    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (250, 245, 233))  # the app's cream, behind transparent areas
        flat.paste(rgba, mask=rgba.getchannel("A"))
        image = flat
    else:
        image = image.convert("RGB")
    image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    image.save(out, format="JPEG", quality=82, optimize=True, progressive=True)
    return out.getvalue()


def _directory(settings: Settings) -> Path:
    path = Path(settings.upload_dir) / "masjids"
    path.mkdir(parents=True, exist_ok=True)
    return path


def store_photo(settings: Settings, masjid_id: int, data: bytes) -> str:
    """Writes the processed photo and returns its public URL path. The name changes on every upload."""
    jpeg = normalise_image(data, settings.photo_max_dimension)
    name = f"masjid-{masjid_id}-{secrets.token_hex(6)}.jpg"
    directory = _directory(settings)
    tmp = directory / f".{name}.tmp"
    tmp.write_bytes(jpeg)
    tmp.replace(directory / name)
    return f"{PHOTO_URL_PREFIX}{name}"


def remove_photo(settings: Settings, photo_url: str | None) -> None:
    """Deletes a stored upload; ignores any URL that is not one of ours."""
    if not photo_url or not photo_url.startswith(PHOTO_URL_PREFIX):
        return
    name = Path(photo_url[len(PHOTO_URL_PREFIX):]).name  # never lets a crafted URL leave the folder
    (Path(settings.upload_dir) / "masjids" / name).unlink(missing_ok=True)
