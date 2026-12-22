"""Keep other websites away from an app that has no login.

A page on another site can make the visitor's browser send requests to 127.0.0.1, directly or by
pointing its own domain name there. The Host check stops the second, the other checks the first.
"""

from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class LocalOnly:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":  # there are none, and the checks below don't cover them
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] == "http" and (why := refusal(Request(scope))):
            await PlainTextResponse(why, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def refusal(request: Request) -> str | None:
    """Why this request is turned away, or None to let it in."""
    host = request.headers.get("host", "")
    if urlsplit(f"//{host}").hostname not in LOCAL_HOSTS:
        return "this app only answers to 127.0.0.1 and localhost"
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != host:
        return "requests from other sites are refused"
    # Following a link here is fine; another site loading or posting to the app is not.
    another_site = request.headers.get("sec-fetch-site") in ("cross-site", "same-site")
    following_a_link = (
        request.method == "GET" and request.headers.get("sec-fetch-mode") == "navigate"
    )
    if another_site and not following_a_link:
        return "requests from other sites are refused"
    return None
