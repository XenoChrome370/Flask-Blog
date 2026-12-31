from django.conf import settings
from django.contrib.staticfiles.storage import ManifestStaticFilesStorage
from django.core.files.storage import FileSystemStorage


class AppStaticFilesStorage(ManifestStaticFilesStorage):
    def url(self, name, force=False):
        if settings.DEBUG:
            return FileSystemStorage.url(self, name)
        try:
            return super().url(name, force=force)
        except ValueError:
            return FileSystemStorage.url(self, name)
