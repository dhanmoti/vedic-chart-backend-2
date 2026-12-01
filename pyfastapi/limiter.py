import os

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address


def client_ip(request: Request) -> str:
    # Cloud Run appends the caller's address to X-Forwarded-For; earlier entries are
    # client-supplied, and the socket peer is Google's proxy.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    return forwarded or get_remote_address(request)


limiter = Limiter(
    key_func=client_ip,
    default_limits=[os.getenv("RATE_LIMIT_DEFAULT", "30/minute")],
)
