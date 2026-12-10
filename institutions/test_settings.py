"""Isolated, in-memory institutional-core tests; never connects to the project database."""
from config.settings.base import *  # noqa: F403
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
ALLOWED_HOSTS = ['testserver', 'localhost']
CELERY_TASK_ALWAYS_EAGER = True
