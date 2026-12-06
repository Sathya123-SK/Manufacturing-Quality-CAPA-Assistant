"""Evidence-image validation and sanitisation.

The file type is determined from the image *content* (Pillow), never from the filename or
client-supplied MIME type. The image is decoded fully, size-limited, EXIF/metadata stripped by
re-encoding, and stored under a random server-generated name.
"""
import io
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError

from . import config as C

ALLOWED = {'JPEG': ('.jpg', 'JPEG'), 'PNG': ('.png', 'PNG'), 'WEBP': ('.webp', 'WEBP')}
Image.MAX_IMAGE_PIXELS = C.MAX_IMAGE_PIXELS


class ImageError(ValueError):
    pass


def sanitise(content: bytes):
    """Return (bytes, extension). Raises ImageError for anything not a clean JPG/PNG/WEBP."""
    if not content:
        raise ImageError('The uploaded file is empty.')
    if len(content) > C.MAX_IMAGE_BYTES:
        raise ImageError('Image must be 5 MB or smaller.')
    try:
        with Image.open(io.BytesIO(content)) as im:
            fmt = im.format
            if fmt not in ALLOWED:
                raise ImageError('Upload JPG, PNG or WEBP images only.')
            im.load()  # full decode: catches truncated / malformed files
            im = ImageOps.exif_transpose(im)
            if im.width * im.height > C.MAX_IMAGE_PIXELS:
                raise ImageError('Image dimensions are too large.')
            ext, save_fmt = ALLOWED[fmt]
            if save_fmt == 'JPEG' and im.mode not in ('RGB', 'L'):
                im = im.convert('RGB')
            out = io.BytesIO()
            im.save(out, format=save_fmt)  # re-encode: drops EXIF, GPS and embedded payloads
            return out.getvalue(), ext
    except ImageError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, ValueError):
        raise ImageError('The uploaded file is not a valid image.')


def store(content: bytes) -> str:
    data, ext = sanitise(content)
    name = f'{uuid.uuid4().hex}{ext}'
    (C.upload_dir() / name).write_bytes(data)
    return name
