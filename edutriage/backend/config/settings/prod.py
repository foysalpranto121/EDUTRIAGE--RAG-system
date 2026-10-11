"""Demo deployment (e.g. waitress on the LAN, plan §3.2)."""

from .base import *  # noqa: F403
from .base import REST_FRAMEWORK, env

DEBUG = False

REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"] = ["rest_framework.renderers.JSONRenderer"]

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
# The LAN demo is plain HTTP; switch these on once the app sits behind HTTPS.
SESSION_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=False)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
