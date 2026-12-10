"""Django PostgreSQL configuration for hosted and local installations.

No old MySQL data is imported: new installations start with clean migrations.
"""
from urllib.parse import parse_qs, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured


def postgres_settings(env):
    url = (env.get("DATABASE_URL") or "").strip()
    if not url:
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env.get("DB_NAME", "madaar"),
            "USER": env.get("DB_USER", "postgres"),
            "PASSWORD": env.get("DB_PASSWORD", ""),
            "HOST": env.get("DB_HOST", "127.0.0.1"),
            "PORT": env.get("DB_PORT", "5432"),
            "CONN_MAX_AGE": 0,
        }
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("postgres", "postgresql") or not parts.hostname or not parts.username:
            raise ValueError("invalid connection URL")
        if parts.fragment:
            raise ValueError("fragments not supported")
        db_name = unquote(parts.path.lstrip("/"))
        if not db_name or "/" in db_name:
            raise ValueError("missing database name")
        port = parts.port or 5432
        if not 1 <= port <= 65535:
            raise ValueError("invalid port")
        params = parse_qs(parts.query, strict_parsing=True, keep_blank_values=True)
        if set(params) - {"sslmode"} or any(len(values) != 1 for values in params.values()):
            raise ValueError("unsupported connection options")
        if params.get("sslmode", [""])[0] not in ("", "disable", "allow", "prefer", "require", "verify-ca", "verify-full"):
            raise ValueError("invalid sslmode")
        options = {"sslmode": params["sslmode"][0]} if "sslmode" in params else {}
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": db_name,
            "USER": unquote(parts.username),
            "PASSWORD": unquote(parts.password or ""),
            "HOST": parts.hostname,
            "PORT": str(port),
            "OPTIONS": options,
            "CONN_MAX_AGE": 0,
        }
    except (ValueError, TypeError) as exc:
        # Never disclose DATABASE_URL, passwords, or the original exception in responses.
        raise ImproperlyConfigured(
            "Invalid PostgreSQL DATABASE_URL. Use postgresql://user:password@host:5432/dbname."
        ) from None
