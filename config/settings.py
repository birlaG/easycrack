import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Minimal .env loader (real environment variables win).
_env = BASE_DIR / ".env"
if _env.exists():
    for line in _env.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or ("dev-only-key" if DEBUG else None)
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
# GitHub Codespaces serves the app on its own address; allow it (development only).
if DEBUG and os.environ.get("CODESPACE_NAME"):
    _host = (f"{os.environ['CODESPACE_NAME']}-8000."
             f"{os.environ.get('GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN', 'app.github.dev')}")
    ALLOWED_HOSTS.append(_host)
    CSRF_TRUSTED_ORIGINS = [f"https://{_host}", "https://localhost:8000"]

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "core",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "core.device.OneDevice",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "core.context.shop",
    ]},
}]
# SQLite (with FTS5 full-text search) is used on purpose: no extra server to run.
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": BASE_DIR / "db.sqlite3",
    "OPTIONS": {"timeout": 30, "init_command": "PRAGMA journal_mode=WAL;",
                "transaction_mode": "IMMEDIATE"},
}}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"
if not DEBUG:
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Best first. A model without its key in .env is skipped; if one fails, the next is tried.
AI_CHAIN = [e.strip() for e in os.environ.get("AI_CHAIN", ",".join([
    "claude:claude-fable-5-2", "claude:claude-opus-5-6",
    "puter:claude-fable-5-2", "puter:claude-opus-5-6",
    "gemini:gemini-4-hydrogen", "gemini:gemini-3.8-flash", "gemini:gemini-3.5-flash-lite",
    "groq:openai/gpt-oss-120b", "openrouter:openrouter/free",
    "local:" + os.environ.get("LOCAL_AI_MODEL", ""),
])).split(",") if e.strip()]
# Razorpay: leave empty to keep everything free.
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
# With no Razorpay keys, "test payments" unlock exams without money so the flow can be tried.
# Only in development; on by default in GitHub Codespaces.
TEST_PAYMENTS = DEBUG and os.environ.get("TEST_PAYMENTS", "1" if os.environ.get("CODESPACE_NAME") else "0") == "1"
# SMS login (MSG91). Without these, development shows the OTP on screen.
MSG91_AUTH_KEY = os.environ.get("MSG91_AUTH_KEY", "")
MSG91_TEMPLATE_ID = os.environ.get("MSG91_TEMPLATE_ID", "")
# Only these providers may add to a shared note without an admin approving it.
AI_TRUSTED = [p.strip() for p in os.environ.get("AI_TRUSTED", "claude").split(",") if p.strip()]
DOUBTS_PER_DAY = int(os.environ.get("DOUBTS_PER_DAY", "10"))
# Add confident doubt answers to the shared note at once; 0 = admin approves each one first.
NOTE_AUTO_ADD = os.environ.get("NOTE_AUTO_ADD", "1") == "1"

# Without Redis, tasks run inside the web request (fine for trying it out only).
CELERY_BROKER_URL = os.environ.get("REDIS_URL", "")
CELERY_TASK_ALWAYS_EAGER = not CELERY_BROKER_URL
CELERY_TASK_ACKS_LATE = True
