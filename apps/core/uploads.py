"""Checks shared by every uploaded image (space photos, avatars) and the cleanup of
replaced files."""

import logging

from rest_framework import serializers

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def image_error_messages(label: str) -> dict:
    """Messages of an ImageField sent as multipart/form-data, e.g. label="La fotografía"."""
    return {
        "invalid_image": f"{label} debe ser una imagen JPG, PNG o WEBP.",
        "invalid": f"Envía {label.lower()} como archivo (multipart/form-data).",
        "empty": f"El archivo de {label.lower()} está vacío.",
        "max_length": "El nombre del archivo no puede superar {max_length} caracteres.",
    }


def validate_image(image_file, label: str):
    """JPG, PNG or WEBP up to 5 MB. An empty value means "remove it" and is stored as ""."""
    if not image_file:
        # The columns are NOT NULL: "no image" is stored as an empty path.
        return ""
    if image_file.size > MAX_IMAGE_BYTES:
        raise serializers.ValidationError(f"{label} no puede pesar más de 5 MB.")
    # Django already opened the file with Pillow; `image.format` is the real format,
    # whatever the file's extension says.
    image = getattr(image_file, "image", None)
    if image is None or image.format not in ALLOWED_IMAGE_FORMATS:
        raise serializers.ValidationError(image_error_messages(label)["invalid_image"])
    return image_file


def delete_replaced(storage, name: str) -> None:
    """Remove a file nothing uses any more (the bucket would keep it forever).

    The change is already saved, so a storage failure is only logged: the request
    still succeeds and the orphan file can be removed by hand.
    """
    if not name:
        return
    try:
        storage.delete(name)
    except Exception:
        logger.exception("Could not delete the replaced file %s.", name)
