
from .settings import *

# Safety guard: tests must never use a production database.
if DATABASES["default"]["ENGINE"] != "django.db.backends.sqlite3":
    raise RuntimeError(
        "Tests are restricted to the local SQLite database."
    )

# Dedicated test database, separate from db.sqlite3.
DATABASES["default"]["TEST"] = {
    "NAME": BASE_DIR / "semar_test.sqlite3",
}
