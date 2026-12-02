from project.settings import *  # noqa: F401,F403

# Local-only development settings for visual QA.
# Does NOT modify settings.py or test_settings.py.
# Uses a local SQLite file; never connects to production PostgreSQL.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "semar_local.sqlite3",  # noqa: F405
    }
}
DEBUG = True

# Local-only: make the project-level static/ directory discoverable.
STATICFILES_DIRS = [BASE_DIR / "static"]