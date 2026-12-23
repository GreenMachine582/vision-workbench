"""Keep other websites away from an app that has no login.

A page on another site can make the visitor's browser send requests to 127.0.0.1, directly or by
pointing its own domain name there. The Host check stops the second, the other checks the first.
"""

import secrets
from urllib.parse import urlsplit

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import vision_workbench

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


class ContentPolicy:
    """Only the app's own scripts run, so text from a pipeline can't act as one and save code.

    Inline scripts need this request's nonce, which templates read from `request.state.csp_nonce`.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        nonce = secrets.token_urlsafe(16)
        scope.setdefault("state", {})["csp_nonce"] = nonce
        policy = (
            f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )

        async def with_policy(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = policy
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        await self.app(scope, receive, with_policy)


class Fresh:
    """An update changes the styles and scripts under the same addresses, so the browser is told to
    ask before using what it kept. Every reply says which version of the app sent it, and what an
    update is doing while one is under way.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_version(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-VW-Version"] = vision_workbench.__version__
                headers.setdefault("Cache-Control", "no-cache")
                updating = getattr(scope["app"].state, "updating", None)
                if updating and (doing := updating()):
                    headers["X-VW-Updating"] = doing
            await send(message)

        await self.app(scope, receive, with_version)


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
