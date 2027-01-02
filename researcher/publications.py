"""Dependency-free publication SDK and read-only remote client."""

import json
from contextlib import closing

from .publication_contract import VERSION, InvalidCursor, record
from .publication_store import Feed, Publisher

__all__ = ["VERSION", "Client", "Feed", "InvalidCursor", "Publisher", "record"]


class Client:
    """Remote read-only SDK. No redirect following or implicit proxy credentials."""

    def __init__(self, origin, token, timeout=10):
        from urllib.parse import urlsplit

        url = urlsplit(origin)
        if (
            not url.hostname
            or url.username is not None
            or url.path not in ("", "/")
            or url.query
            or url.fragment
            or url.scheme not in ("http", "https")
            or (url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"})
        ):
            raise ValueError("Use an HTTPS origin or loopback")
        self._url, self._token, self._timeout = url, token, timeout
        self._binding = None

    def _read(self, operation, **kwargs):
        from http.client import HTTPConnection, HTTPSConnection
        from urllib.parse import urlencode

        url = self._url
        connection = HTTPSConnection if url.scheme == "https" else HTTPConnection
        params = urlencode({k: v for k, v in kwargs.items() if v is not None})
        path = "/v1/publications/" + operation + ("?" + params if params else "")
        with closing(connection(url.hostname, url.port, timeout=self._timeout)) as conn:
            conn.request("GET", path, headers={"Authorization": "Bearer " + self._token})
            res = conn.getresponse()
            if res.status in (401, 403):
                raise PermissionError("No publication grant")
            if res.status == 409:
                raise InvalidCursor("Restart snapshot")
            if res.status == 404:
                raise LookupError("Unavailable publication")
            if res.status != 200:
                raise OSError(f"Publication read failed ({res.status})")
            data = json.loads(res.read())
            if data["version"].split(".")[0] != VERSION.split(".")[0]:
                raise ValueError("Incompatible publication version")
            generation = data.get("generation") or data["event_id"].split(":")[0]
            binding = data["instance"], data["dataset"], generation
            if self._binding is not None and binding != self._binding:
                raise PermissionError("Binding changed")
            self._binding = binding
            return data

    def describe(self):
        return self._read("describe")

    def snapshot(self, cursor=None, limit=100):
        return self._read("snapshot", cursor=cursor, limit=limit)

    def changes(self, cursor, limit=100):
        return self._read("changes", cursor=cursor, limit=limit)

    def resolve(self, kind, id, revision):
        return self._read("resolve", kind=kind, id=id, revision=revision)
