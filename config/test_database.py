from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.database import postgres_settings


class PostgreSQLConfigurationTests(SimpleTestCase):
    def test_url_with_encoded_credentials_and_ssl(self):
        result = postgres_settings({
            "DATABASE_URL": "postgresql://teacher:p%40ss%3Aword@pg.internal:6543/madaar?sslmode=require",
        })
        self.assertEqual(result["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(result["NAME"], "madaar")
        self.assertEqual(result["USER"], "teacher")
        self.assertEqual(result["PASSWORD"], "p@ss:word")
        self.assertEqual(result["HOST"], "pg.internal")
        self.assertEqual(result["PORT"], "6543")
        self.assertEqual(result["OPTIONS"], {"sslmode": "require"})

    def test_legacy_postgres_scheme_and_default_port(self):
        result = postgres_settings({"DATABASE_URL": "postgres://a:b@localhost/example"})
        self.assertEqual(result["PORT"], "5432")
        self.assertEqual(result["NAME"], "example")

    def test_fallback_to_individual_postgres_settings(self):
        result = postgres_settings({
            "DB_NAME": "madaar_test", "DB_USER": "local",
            "DB_PASSWORD": "local-secret", "DB_HOST": "localhost", "DB_PORT": "5433",
        })
        self.assertEqual(result["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(result["HOST"], "localhost")
        self.assertEqual(result["PORT"], "5433")

    def test_unsupported_or_invalid_urls_fail_without_secret_leaks(self):
        for url in (
            "mysql://someone:secret@host/db",
            "postgresql://someone:secret@host/",
            "postgresql://someone:secret@host:notaport/db",
            "postgresql://someone:secret@host/db?other=secret",
        ):
            with self.subTest(url=url), self.assertRaises(ImproperlyConfigured) as error:
                postgres_settings({"DATABASE_URL": url})
            self.assertNotIn("secret", str(error.exception))
