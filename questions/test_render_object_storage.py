from django.core.files.base import ContentFile
from django.test import SimpleTestCase, override_settings

from .private_storage import QuestionPrivateStorage


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "questions_private": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
})
class RenderQuestionStorageTests(SimpleTestCase):
    def test_private_files_roundtrip_without_generating_url(self):
        store = QuestionPrivateStorage()
        name = store.save("question/example.png", ContentFile(b"synthetic image bytes"))
        self.assertTrue(store.exists(name))
        self.assertEqual(store.size(name), len(b"synthetic image bytes"))
        with store.open(name) as file:
            self.assertEqual(file.read(), b"synthetic image bytes")
        with self.assertRaises(ValueError):
            store.url(name)
        store.delete(name)
        self.assertFalse(store.exists(name))
