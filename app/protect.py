"""Wraps the whole app: refuses oversized requests while they arrive, and adds browser security headers.

FastAPI reads a request's body before it checks who is signed in, so without this anyone could fill the memory or disk.
"""
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.config import settings

MAX_BODY = 64 * 1024  # plenty for JSON; only the PDF upload is bigger
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}
# The page's own scripts are inline, so those stay allowed. Nothing can be loaded from or sent to another site.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def max_body(path: str) -> int:
    # the extra room is for the form around the file
    return settings.max_resume_mb * 1024 * 1024 + MAX_BODY if path.endswith("/resume") else MAX_BODY


class Protect:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers, most, got = Headers(scope=scope), max_body(scope["path"]), 0

        async def send_protected(message):
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    out[name] = value
                if scope["path"] != "/docs":  # the API docs page loads its scripts from a CDN
                    out["Content-Security-Policy"] = CSP
                if "https" in (scope["scheme"], headers.get("x-forwarded-proto")):
                    out["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        async def receive_limited():  # the stated length can be missing, so count too
            nonlocal got
            message = await receive()
            got += len(message.get("body", b""))
            if got > most:
                raise HTTPException(413, "That's too large.")
            return message

        length = headers.get("content-length", "0")
        if not length.isdigit() or int(length) > most:
            too_large = JSONResponse({"detail": "That's too large."}, status_code=413, headers={"Connection": "close"})
            return await too_large(scope, receive, send_protected)
        await self.app(scope, receive_limited, send_protected)
