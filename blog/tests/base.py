import tempfile
from io import BytesIO
from pathlib import Path

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from blog.models import User


class BaseTestCase(TestCase):
    PASSWORD = 'StrongPass123!'

    def setUp(self):
        super().setUp()
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self._media_override = override_settings(
            MEDIA_ROOT=self.media_dir.name,
            STORAGES={
                'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                'staticfiles': {'BACKEND': 'blog.storages.AppStaticFilesStorage'},
            },
        )
        self._media_override.enable()
        self.addCleanup(self._media_override.disable)
        cache.clear()
        self.addCleanup(cache.clear)

    def create_user(self, username, password=None, **kwargs):
        kwargs.setdefault('email', f'{username}@example.com')
        return User.objects.create_user(username=username, password=password or self.PASSWORD, **kwargs)

    def make_png_bytes(self, size=(120, 90), color=(200, 30, 40, 255), mode='RGBA'):
        buf = BytesIO()
        Image.new(mode, size, color).save(buf, format='PNG')
        return buf.getvalue()

    def make_jpeg_bytes(self, size=(120, 90), color=(30, 160, 90), orientation=None):
        buf = BytesIO()
        img = Image.new('RGB', size, color)
        if orientation is not None:
            exif = Image.Exif()
            exif[274] = orientation
            exif[315] = 'Should be stripped'
            img.save(buf, format='JPEG', quality=95, exif=exif)
        else:
            img.save(buf, format='JPEG', quality=95)
        return buf.getvalue()

    def make_gif_bytes(self, frames=2):
        buf = BytesIO()
        colors = [(255, 0, 0), (0, 0, 255), (0, 200, 0), (255, 255, 0)]
        images = [Image.new('RGB', (30, 30), colors[i % len(colors)]) for i in range(frames)]
        images[0].save(
            buf,
            format='GIF',
            save_all=True,
            append_images=images[1:],
            duration=100,
            loop=0,
        )
        return buf.getvalue()

    def upload(self, name, data, content_type='image/png'):
        return SimpleUploadedFile(name, data, content_type=content_type)

    def media_files(self):
        root = Path(self.media_dir.name)
        if not root.exists():
            return []
        return sorted(str(p.relative_to(root)) for p in root.rglob('*') if p.is_file())
