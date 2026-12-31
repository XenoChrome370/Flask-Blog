from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.utils.text import get_valid_filename
from PIL import Image, ImageOps

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
EXPECTED_FORMATS = {
    'png': {'PNG'},
    'jpg': {'JPEG'},
    'jpeg': {'JPEG'},
    'gif': {'GIF'},
}


def allowed_file(filename):
    if not filename or '.' not in filename:
        return False
    return filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def _safe_stem(filename):
    stem = Path(filename or '').stem
    cleaned = get_valid_filename(stem)[:60].strip('.')
    return cleaned or 'image'


def _size_limit_mb():
    return round(settings.MAX_IMAGE_FILE_SIZE / (1024 * 1024), 1)


def normalize_image(uploaded, *, max_dimension=None):
    max_dimension = max_dimension or settings.MAX_IMAGE_DIMENSION
    if not uploaded or not getattr(uploaded, 'name', ''):
        raise ValidationError('No image file was provided.')

    if uploaded.size > settings.MAX_IMAGE_FILE_SIZE:
        raise ValidationError(f'Each image must be {_size_limit_mb():g} MB or smaller.')

    original_name = uploaded.name
    ext = original_name.rsplit('.', 1)[1].lower() if '.' in original_name else ''
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError('Only PNG, JPG, JPEG, and GIF images are allowed.')

    try:
        uploaded.seek(0)
    except (AttributeError, OSError):
        pass

    try:
        with Image.open(uploaded) as probe:
            if probe.format not in EXPECTED_FORMATS[ext]:
                raise ValidationError('The file content does not match its image extension.')
            width, height = probe.size
            if width < 1 or height < 1 or width * height > settings.MAX_IMAGE_PIXELS:
                raise ValidationError('This image resolution is too large.')
            if probe.format == 'GIF':
                frames = getattr(probe, 'n_frames', 1)
                if frames > settings.MAX_GIF_FRAMES:
                    raise ValidationError('This animated GIF has too many frames.')
                probe.seek(frames - 1)
                probe.load()
        if ext == 'gif':
            uploaded.seek(0)
            data = uploaded.read()
            return ContentFile(data, name=f'{_safe_stem(original_name)}.gif')

        uploaded.seek(0)
        with Image.open(uploaded) as opened:
            img = ImageOps.exif_transpose(opened)
            img.load()

            has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
            if has_alpha:
                img = img.convert('RGBA')
                out_format, out_ext = 'PNG', '.png'
                save_kwargs = {'optimize': True}
            else:
                img = img.convert('RGB')
                out_format, out_ext = 'JPEG', '.jpg'
                save_kwargs = {'quality': 85, 'optimize': True, 'progressive': True}

            img.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            buffer = BytesIO()
            img.save(buffer, format=out_format, **save_kwargs)
        return ContentFile(buffer.getvalue(), name=f'{_safe_stem(original_name)}{out_ext}')
    except ValidationError:
        raise
    except Image.DecompressionBombError:
        raise ValidationError('This image resolution is too large.')
    except Exception:
        raise ValidationError('The uploaded file is not a valid image.')


def normalize_image_list(files, *, max_images=None, max_dimension=None):
    max_images = max_images or settings.MAX_IMAGES_PER_POST
    cleaned_files = [f for f in (files or []) if f and getattr(f, 'name', '')]
    if len(cleaned_files) > max_images:
        raise ValidationError(f'You can upload up to {max_images} images at a time.')
    return [
        normalize_image(f, max_dimension=max_dimension)
        for f in cleaned_files
    ]
