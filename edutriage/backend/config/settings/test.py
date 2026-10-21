"""pytest settings. Tests use the local PostgreSQL server; Django creates test_edutriage itself."""

from .base import *  # noqa: F403
from .base import DATABASES, HUEY, REST_FRAMEWORK, env

# Separate concurrent test workers/tasks without touching the development DB.
DATABASES["default"]["TEST"] = {"NAME": env("TEST_DATABASE_NAME", default="test_edutriage")}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {
    "anon": "10000/minute",
    "user": "10000/minute",
    "auth": "10000/minute",
}

# Run Huey tasks immediately in-process during tests (no worker needed).
HUEY["immediate"] = True
HUEY["immediate_use_memory"] = True

# Skip sleeps in the mock pipeline so tests are fast.
HUEY_FAST_MOCK = True
