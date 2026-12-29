import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.core.redis_client import check_redis_health  # noqa: E402
from app.database.session import check_database_health  # noqa: E402


def main() -> int:
    settings = get_settings()
    print(f"Checking dependencies for {settings.app_name} (env={settings.app_env})...")

    db_result = check_database_health()
    print(f"PostgreSQL: {db_result}")

    redis_result = check_redis_health()
    print(f"Redis:      {redis_result}")

    if db_result["status"] == "healthy" and redis_result["status"] == "healthy":
        print("OK: All data services are reachable.")
        return 0
    print("FAIL: One or more data services are unreachable.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
