"""Bounded, same-origin GET-only transport. No endpoint crawling."""

from dataclasses import dataclass
import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Unavailable(Exception):
    pass


@dataclass(frozen=True)
class Response:
    status: int
    content_type: str
    body: bytes

    def json(self):
        def object_pairs(pairs):
            obj = {}
            for key, value in pairs:
                if key in obj:
                    raise ValueError("Duplicate JSON key")
                obj[key] = value
            return obj

        def invalid_constant(_):
            raise ValueError("Non-finite JSON value")

        return json.loads(
            self.body.decode("utf-8"), object_pairs_hook=object_pairs,
            parse_constant=invalid_constant,
        )


class Transport:
    def __init__(self, base_url, timeout=10, max_requests=25, max_bytes=5_000_000,
                 token=None):
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or any(c.isspace() for c in base_url)
        ):
            raise ValueError("Use an explicit HTTP(S) base URL without credentials, query or fragment")
        if token and parsed.scheme != "https":
            raise ValueError("Bearer authentication requires HTTPS")
        if token and any(c in token for c in "\r\n"):
            raise ValueError("Invalid bearer token")
        if not 0 < timeout <= 60 or not 1 <= max_requests <= 100 or not 1 <= max_bytes <= 20_000_000:
            raise ValueError("Invalid transport budget")
        self.base_url = base_url.rstrip("/")
        self.timeout, self.max_requests, self.max_bytes = timeout, max_requests, max_bytes
        self.headers = {
            "Accept": "application/json",
            "User-Agent": "GA4GH-Service-Registry-Conformance/0.1",
            "Accept-Encoding": "identity",
        }
        if token:
            self.headers["Authorization"] = "Bearer " + token
        self.count = 0
        self.opener = build_opener(NoRedirect())

    def get(self, relative):
        if not relative.startswith("/") or relative.startswith("//") or "#" in relative:
            raise ValueError("Expected a relative API path")
        if self.count >= self.max_requests:
            raise Unavailable("Request budget exhausted")
        self.count += 1
        request = Request(self.base_url + relative, method="GET", headers=self.headers)
        try:
            try:
                reply = self.opener.open(request, timeout=self.timeout)
            except HTTPError as error:
                reply = error
            with reply:
                body = reply.read(self.max_bytes + 1)
                if len(body) > self.max_bytes:
                    raise Unavailable("Response body exceeded byte limit")
                return Response(reply.code, reply.headers.get("Content-Type", ""), body)
        except (URLError, TimeoutError, OSError, HTTPException):
            raise Unavailable("Network or TLS request failed") from None
