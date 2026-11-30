"""Authentication decorator for HTTP handlers."""
from functools import wraps


def require_auth(fn):
    @wraps(fn)
    def wrapper(request, *args, **kwargs):
        if not getattr(request, "user", None):
            return {"error": "unauthorized"}, 401
        return fn(request, *args, **kwargs)

    return wrapper
