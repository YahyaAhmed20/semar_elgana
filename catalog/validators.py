
from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

MAX_IMAGE_SIZE = 5 * 1024 * 1024
MAX_IMAGE_WIDTH = 5000
MAX_IMAGE_HEIGHT = 5000

ALLOWED_IMAGE_FORMATS = {
    "JPEG",
    "PNG",
    "WEBP",
}


def validate_catalog_image(image_file):
    if not image_file:
        return

    if image_file.size > MAX_IMAGE_SIZE:
        raise ValidationError(
            "حجم الصورة يجب ألا يتجاوز 5 ميجابايت."
        )

    try:
        image_file.seek(0)

        with Image.open(image_file) as image:
            image_format = image.format
            width, height = image.size
            image.verify()

        if image_format not in ALLOWED_IMAGE_FORMATS:
            raise ValidationError(
                "صيغة الصورة غير مدعومة. "
                "الصيغ المسموحة: JPEG وPNG وWebP."
            )

        if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
            raise ValidationError(
                "أبعاد الصورة يجب ألا تتجاوز "
                "5000 × 5000 بكسل."
            )

    except ValidationError:
        raise

    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
    ):
        raise ValidationError(
            "الملف المرفوع ليس صورة صالحة."
        )

    finally:
        if hasattr(image_file, "seek"):
            image_file.seek(0)
