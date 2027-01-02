"""Dedicated publication service. Never mount the workspace or execution routes here."""

import hashlib
import hmac
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse

from researcher.publication_store import StorageError
from researcher.publications import Feed, InvalidCursor
from researcher.storage import FileStore


def create_app(config):
    config = Path(config)
    app = FastAPI(title="Researcher publications", version="1.0", docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def private(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.exception_handler(InvalidCursor)
    async def stale(request, exc):
        return JSONResponse({"detail": "Restart snapshot"}, status_code=409)

    @app.exception_handler(LookupError)
    async def missing(request, exc):
        return JSONResponse({"detail": "Unavailable publication"}, status_code=404)

    @app.exception_handler(PermissionError)
    @app.exception_handler(StorageError)
    async def offline(request, exc):
        return JSONResponse({"detail": "Index unavailable"}, status_code=503)

    def authorized(authorization: str = Header(default="")):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or len(token) < 32:
            raise HTTPException(401, "Bearer token required")
        digest = hashlib.sha256(token.encode()).hexdigest()
        try:
            grants = FileStore.load(config)["grants"]
            matches = [g for g in grants if hmac.compare_digest(g["sha256"], digest)]
            if len(matches) != 1:
                raise HTTPException(403, "No grant")
            grant = matches[0]
            feed = Feed(grant["path"], binding=tuple(grant[k] for k in ("instance", "dataset", "generation")))
            return feed
        except (OSError, TypeError, ValueError, KeyError):
            raise HTTPException(503, "Grant configuration unavailable") from None

    grant_feed = Depends(authorized)

    @app.get("/v1/publications/describe")
    def describe(feed=grant_feed):
        return feed.describe()

    @app.get("/v1/publications/snapshot")
    def snapshot(cursor: str | None = None, limit: int = Query(100, ge=1, le=200), feed=grant_feed):
        return feed.snapshot(cursor, limit)

    @app.get("/v1/publications/changes")
    def changes(cursor: str, limit: int = Query(100, ge=1, le=200), feed=grant_feed):
        return feed.changes(cursor, limit)

    @app.get("/v1/publications/resolve")
    def resolve(kind: str, id: str, revision: int, feed=grant_feed):
        return feed.resolve(kind, id, revision)

    return app


def factory():
    return create_app(os.environ["RESEARCHER_PUBLICATION_GRANTS"])
