import logging
import os
import time
import traceback
from datetime import datetime, timezone

from fastapi import Header, HTTPException

import firebase_admin
from firebase_admin import app_check
from firebase_admin import exceptions as firebase_exceptions


logger = logging.getLogger("uvicorn.error")

# -------------------------------------------------------------------
# Firebase Initialization (Cloud Run friendly)
# -------------------------------------------------------------------
if not firebase_admin._apps:
    firebase_admin.initialize_app()


def _monitor_mode_active() -> bool:
    raw = os.getenv("APP_CHECK_MONITOR_UNTIL", "").strip()
    if not raw:
        return False
    try:
        deadline = datetime.fromisoformat(raw)
    except ValueError:
        deadline = None
    if deadline is None or deadline.tzinfo is None:
        logger.error(
            "APP_CHECK_MONITOR_UNTIL must be ISO 8601 with a timezone; enforcing App Check."
        )
        return False
    return datetime.now(timezone.utc) < deadline


# -------------------------------------------------------------------
# App Check Dependency
# -------------------------------------------------------------------
async def verify_app_check(
    token: str = Header(None, alias="X-Firebase-AppCheck"),
):
    """Verifies Firebase App Check token. Required for all protected endpoints."""
    if os.getenv("BYPASS_APP_CHECK", "").strip().lower() in ("1", "true", "yes"):
        return {"bypassed": True}

    monitor = _monitor_mode_active()

    if not token:
        if monitor:
            logger.warning("app_check mode=monitor result=missing")
            return {"monitor": True}
        raise HTTPException(
            status_code=401,
            detail="X-Firebase-AppCheck header is missing.",
        )

    verify_started = time.perf_counter()
    try:
        claims = app_check.verify_token(token)
        logger.debug(
            "app_check_verify status=success duration_ms=%.2f",
            (time.perf_counter() - verify_started) * 1000,
        )
        if monitor:
            logger.info("app_check mode=monitor result=verified")
        return claims
    except firebase_exceptions.FirebaseError as e:
        logger.debug(
            "app_check_verify status=failure kind=firebase_error duration_ms=%.2f",
            (time.perf_counter() - verify_started) * 1000,
        )
        if monitor:
            logger.warning("app_check mode=monitor result=invalid code=%s", e.code)
            return {"monitor": True}
        logger.warning("App Check FirebaseError: %s | %s", e.code, e.message)
        raise HTTPException(status_code=401, detail="Invalid App Check token.")
    except Exception as e:
        logger.debug(
            "app_check_verify status=failure kind=unknown duration_ms=%.2f",
            (time.perf_counter() - verify_started) * 1000,
        )
        if monitor:
            # No traceback: during a mass App Check failure this fires on every request.
            logger.warning(
                "app_check mode=monitor result=invalid error=%s", type(e).__name__
            )
            return {"monitor": True}
        logger.error(
            "App Check Unknown Error: %s\n%s",
            repr(e),
            traceback.format_exc(),
        )
        raise HTTPException(status_code=401, detail="Invalid App Check token.")
