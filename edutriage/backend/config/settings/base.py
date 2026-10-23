"""Settings shared by every environment. Machine-specific values and secrets come from .env."""

import sys
from datetime import timedelta
from pathlib import Path

import environ

BACKEND_DIR = Path(__file__).resolve().parents[2]  # edutriage/backend
PROJECT_DIR = BACKEND_DIR.parent  # edutriage/

# Make edutriage_core and pipeline_adapter importable from the project root.
_CORE_PATH = str(PROJECT_DIR)
if _CORE_PATH not in sys.path:
    sys.path.insert(0, _CORE_PATH)

env = environ.Env()
environ.Env.read_env(BACKEND_DIR / ".env")


def env_path(name: str, default: Path) -> Path:
    """Read a path from .env; relative paths are resolved from the backend folder."""
    path = Path(env(name, default=str(default)))
    return path if path.is_absolute() else (BACKEND_DIR / path).resolve()


SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "rest_framework",
    "rest_framework_simplejwt",
    "django_filters",
    "corsheaders",
    "drf_spectacular",
    "apps.accounts",
    "apps.curriculum",
    "apps.tutor",
    "apps.system",
    "apps.research",
    "apps.annotation",
    "huey.contrib.djhuey",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# PostgreSQL only (plan §7.7): tests run against it too, so JSONB and constraints behave as in the app.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", default="EduTriage"),
        "USER": env("DB_USER", default="postgres"),
        "PASSWORD": env("DB_PASSWORD"),
        "HOST": env("DB_HOST", default="localhost"),
        "PORT": env.int("DB_PORT", default=5432),
        "CONN_MAX_AGE": env.int("DB_CONN_MAX_AGE", default=60),
        "CONN_HEALTH_CHECKS": True,
        "TEST": {"NAME": env("DB_TEST_NAME", default="test_edutriage")},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# Folder holding pg_dump.exe for the pre-run research backups (plan §7.7); empty means it is on PATH.
PG_BIN = env("PG_BIN", default="")

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Local data lives outside git (plan §5): datasets, indexes, uploads, backups.
DATA_DIR = env_path("DATA_DIR", PROJECT_DIR / "data")
MEDIA_ROOT = env_path("MEDIA_DIR", DATA_DIR / "media")
MEDIA_URL = "media/"
STATIC_ROOT = DATA_DIR / "static"
STATIC_URL = "static/"

CORS_ALLOWED_ORIGINS = env.list(
    "CORS_ALLOWED_ORIGINS", default=["http://localhost:5174", "http://127.0.0.1:5174"]
)
CORS_URLS_REGEX = r"^/api/.*$"
# Downloads take the server's file name (reviewer workbooks name the reviewer and the time).
CORS_EXPOSE_HEADERS = ["Content-Disposition"]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.StandardPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON", default="60/minute"),
        # The frontend polls run status about once a second, so the per-user rate is generous.
        "user": env("THROTTLE_USER", default="1200/minute"),
        "auth": env("THROTTLE_AUTH", default="20/minute"),
    },
    "EXCEPTION_HANDLER": "apps.common.exceptions.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

# Search weighting (default 0.5 each)
SEARCH_BM25_WEIGHT = env.float("SEARCH_BM25_WEIGHT", default=0.5)
SEARCH_DENSE_WEIGHT = env.float("SEARCH_DENSE_WEIGHT", default=0.5)

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=7)),
    "AUTH_HEADER_TYPES": ("Bearer",),
    "UPDATE_LAST_LOGIN": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "EduTriage API",
    "DESCRIPTION": "REST API for the EduTriage tutor, curriculum, research and annotation tools.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
}

# Pipeline (plan §7.6).  "mock" serves the scripted demo; "real" serves the
# EduTriage pipeline and the nine baselines through the local llama-server.
PIPELINE_MODE = env("PIPELINE_MODE", default="mock")
# IPv4 loopback, like the frontend's dev proxy: llama-server listens on 127.0.0.1, and on Windows
# "localhost" tries ::1 first, which costs about two seconds per generator request before falling back.
LLM_SERVER_URL = env("LLM_SERVER_URL", default="http://127.0.0.1:8080")
# Proposal §6: the generator answers open-form questions; options are kept for scoring only.
# True shows public answer choices to every system, a deviation the paper must declare.
GENERATION_SHOW_ANSWER_OPTIONS = env.bool("GENERATION_SHOW_ANSWER_OPTIONS", default=False)
LLM_MODEL = env("LLM_MODEL", default="qwen2.5-3b-instruct")
LLM_API_KEY = env("LLM_API_KEY", default="")
LLM_TIMEOUT = env.float("LLM_TIMEOUT", default=120.0)

# Verifiers (proposal §5.2).  "lexical" is the dependency-free default that
# always works; "neural" loads MiniCheck, DeBERTa-v3 and bge-small from
# VERIFIER_MODEL_DIR and falls back to lexical when they are not installed.
VERIFIER_BACKEND = env("VERIFIER_BACKEND", default="lexical")
VERIFIER_MODEL_DIR = env_path("VERIFIER_MODEL_DIR", default=DATA_DIR / "models")
RESEARCH_STRICT = env.bool("RESEARCH_STRICT", default=False)
RESEARCH_BOOTSTRAP_SAMPLES = env.int("RESEARCH_BOOTSTRAP_SAMPLES", default=10000)
RESEARCH_MEASURE_GPU = env.bool("RESEARCH_MEASURE_GPU", default=False)
ADAPTIVE_ROUTER_PATH = env_path("ADAPTIVE_ROUTER_PATH", default=DATA_DIR / "models" / "adaptive_router.json")
RETRIEVAL_BACKEND = env("RETRIEVAL_BACKEND", default="lexical")
RETRIEVAL_DEVICE = env("RETRIEVAL_DEVICE", default="cpu")
# Proposal §8.1: put the NLI and claim-support verifiers on the GPU in fp16 when about 1 GB of VRAM is
# free beside the generator (needs a CUDA build of PyTorch); on CPU they stay float32.
VERIFIER_DEVICE = env("VERIFIER_DEVICE", default="cpu")
VERIFIER_DTYPE = env("VERIFIER_DTYPE", default="float32")
EMBEDDING_MODEL_PATH = env_path("EMBEDDING_MODEL_PATH", default=VERIFIER_MODEL_DIR / "embedding")
RERANKER_MODEL_PATH = env_path("RERANKER_MODEL_PATH", default=VERIFIER_MODEL_DIR / "reranker")
RETRIEVAL_CANDIDATE_K = env.int("RETRIEVAL_CANDIDATE_K", default=20)
RETRIEVAL_RRF_K = env.int("RETRIEVAL_RRF_K", default=60)
SCOPE_NLP_MODEL_PATH = env_path("SCOPE_NLP_MODEL_PATH", default=VERIFIER_MODEL_DIR / "scope_nlp")
SCOPE_SIMILARITY_THRESHOLD = env.float("SCOPE_SIMILARITY_THRESHOLD", default=0.8)
CLAIM_SUPPORT_LABEL_INDEX = env.int("CLAIM_SUPPORT_LABEL_INDEX", default=None)
CLAIM_SUPPORT_INPUT_FORMAT = env("CLAIM_SUPPORT_INPUT_FORMAT", default="minicheck")
CLAIM_SUPPORT_SENTENCE_TOKENIZER_PATH = env_path(
    "CLAIM_SUPPORT_SENTENCE_TOKENIZER_PATH", default=DATA_DIR / "evaluation" / "nltk_data"
)
GENERATOR_MODEL_PATH = env_path(
    "GENERATOR_MODEL_PATH",
    default=VERIFIER_MODEL_DIR / "qwen-generator" / "qwen2.5-3b-instruct-q4_k_m.gguf",
)
RELIABILITY_CALIBRATOR_PATH = env_path(
    "RELIABILITY_CALIBRATOR_PATH", default=VERIFIER_MODEL_DIR / "reliability.json"
)
GENERIC_RELIABILITY_CALIBRATOR_PATH = env_path(
    "GENERIC_RELIABILITY_CALIBRATOR_PATH", default=VERIFIER_MODEL_DIR / "generic-reliability.json"
)
EVALUATION_NLI_MODEL_DIR = env_path("EVALUATION_NLI_MODEL_DIR", default=DATA_DIR / "evaluation" / "nli")
EVALUATION_ALIGN_CHECKPOINT = env_path(
    "EVALUATION_ALIGN_CHECKPOINT", default=DATA_DIR / "evaluation" / "alignscore" / "AlignScore-large.ckpt"
)
EVALUATION_ALIGN_BASE_MODEL = env_path(
    "EVALUATION_ALIGN_BASE_MODEL", default=DATA_DIR / "evaluation" / "roberta-large"
)
EVALUATION_FAITHFULNESS_BACKEND = env("EVALUATION_FAITHFULNESS_BACKEND", default="disabled")
# AlignScore-large runs where the score stage has the GPU to itself; validate on the same device.
EVALUATION_ALIGN_DEVICE = env("EVALUATION_ALIGN_DEVICE", default="cpu")
# Independent evidence candidates per claim (BM25 over the learner's scope, plus citations).
EVALUATION_EVIDENCE_TOP_K = env.int("EVALUATION_EVIDENCE_TOP_K", default=5)
EVALUATION_ALIGN_VALIDATION_PATH = env_path(
    "EVALUATION_ALIGN_VALIDATION_PATH", default=DATA_DIR / "evaluation" / "alignscore-validation.json"
)
EVALUATION_SENTENCE_TOKENIZER_PATH = env_path(
    "EVALUATION_SENTENCE_TOKENIZER_PATH", default=DATA_DIR / "evaluation" / "nltk_data"
)
EVALUATION_JUDGE_URL = env("EVALUATION_JUDGE_URL", default="")
EVALUATION_JUDGE_MODEL = env("EVALUATION_JUDGE_MODEL", default="")
EVALUATION_JUDGE_MODEL_PATH = env_path(
    "EVALUATION_JUDGE_MODEL_PATH",
    default=DATA_DIR / "evaluation" / "judge" / "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",
)

# Triage policy and the release gate.
TRIAGE_POLICY_PATH = env_path("TRIAGE_POLICY_PATH", default=DATA_DIR / "models" / "triage_policy.json")
REPAIR_BUDGET = env.int("REPAIR_BUDGET", default=2)
PIPELINE_TOP_K = env.int("PIPELINE_TOP_K", default=5)
GATE_ALPHA = env.float("GATE_ALPHA", default=0.10)
GATE_LAMBDA_HAT = env.float("GATE_LAMBDA_HAT", default=0.50)

# Set to True in test/dev to skip mock pipeline sleeps (plan §7.4).
HUEY_FAST_MOCK = env.bool("HUEY_FAST_MOCK", default=False)

# Where the React app runs; the API server's root page links to it.
FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:5174")

# Huey queue (plan §7.4): SqliteHuey – no Redis or Docker needed, works on Windows.
# Job messages go to a small SQLite file in data/; all results go to PostgreSQL.
HUEY = {
    "huey_class": "huey.SqliteHuey",  # ships with huey, no extra install needed
    "name": "edutriage",
    "filename": str(DATA_DIR / "huey_queue.db"),
    "results": False,  # We don't need Huey's result store; we write to PostgreSQL
    "store_none": False,
    "immediate": env.bool("HUEY_IMMEDIATE", default=False),  # True in tests
    "immediate_use_memory": True,
    "consumer": {
        "workers": 1,
        "worker_type": "thread",  # Required on Windows (plan §12.2)
        "initial_delay": 0.1,
        "backoff": 1.15,
        "max_delay": 10.0,
        "scheduler_interval": 1,
        "periodic": False,
        "check_worker_health": True,
        "health_check_interval": 10,
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
