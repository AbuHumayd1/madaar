from pathlib import Path
from django.conf import settings
from django.core.files.storage import FileSystemStorage, storages
from django.utils.deconstruct import deconstructible


@deconstructible
class QuestionPrivateStorage(FileSystemStorage):
    """No public URL. Production can replace this backend with private object storage."""
    def __init__(self):
        super().__init__(location=getattr(settings, 'QUESTION_PRIVATE_ROOT', Path(settings.BASE_DIR) / 'private-question-media'))

    @property
    def _object_store(self):
        return storages["questions_private"] if "questions_private" in settings.STORAGES else None

    def _open(self, name, mode="rb"):
        store = self._object_store
        return store.open(name, mode) if store is not None else super()._open(name, mode)

    def _save(self, name, content):
        store = self._object_store
        return store.save(name, content) if store is not None else super()._save(name, content)

    def delete(self, name):
        store = self._object_store
        return store.delete(name) if store is not None else super().delete(name)

    def exists(self, name):
        store = self._object_store
        return store.exists(name) if store is not None else super().exists(name)

    def size(self, name):
        store = self._object_store
        return store.size(name) if store is not None else super().size(name)

    def url(self, name):
        raise ValueError('Question media requires an authorized API request.')


private_storage = QuestionPrivateStorage()
