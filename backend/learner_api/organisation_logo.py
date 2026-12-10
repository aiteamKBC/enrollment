"""Normalize uploaded organisation branding before persisting it."""

from base64 import b64decode
from binascii import Error as Base64Error
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_LOGO_BYTES = 2 * 1024 * 1024
MAX_LOGO_PIXELS = 12_000_000
LOGO_SIZE = (880, 400)
LOGO_FORMATS = ("PNG", "JPEG", "WEBP")
LOGO_DATA_TYPES = {"data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64"}


def normalize_organisation_logo(value):
    if not isinstance(value, str):
        raise ValueError("Choose a PNG, JPEG or WebP logo.")
    prefix, _, encoded = value.partition(",")
    if prefix not in LOGO_DATA_TYPES or not encoded:
        raise ValueError("Choose a PNG, JPEG or WebP logo.")
    if len(encoded) > 4 * ((MAX_LOGO_BYTES + 2) // 3):
        raise ValueError("The logo must be 2 MB or smaller.")
    try:
        raw = b64decode(encoded, validate=True)
    except (Base64Error, ValueError) as exc:
        raise ValueError("The logo upload is not a valid image.") from exc
    if len(raw) > MAX_LOGO_BYTES:
        raise ValueError("The logo must be 2 MB or smaller.")

    try:
        with Image.open(BytesIO(raw), formats=LOGO_FORMATS) as original:
            if original.width * original.height > MAX_LOGO_PIXELS:
                raise ValueError("Choose a logo smaller than 12 megapixels.")
            if getattr(original, "is_animated", False):
                raise ValueError("Choose a still logo image.")
            image = ImageOps.exif_transpose(original).convert("RGBA")
            image.thumbnail(LOGO_SIZE, Image.Resampling.LANCZOS)
            output = BytesIO()
            image.save(output, format="WEBP", quality=92)
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("The logo upload must be a valid PNG, JPEG or WebP image.") from exc
    return output.getvalue()
