"""Serve the explorer against one existing local API, without loading a backend."""
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

STATIC = Path(__file__).with_name("static")
BACKEND = httpx.URL("http://127.0.0.1:8090")
app = FastAPI(openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC))


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.api_route("/{path:path}", methods=["GET", "POST"])
async def forward(path: str, request: Request):
    if path.split("/", 1)[0] not in {"workspace", "runs", "api"}:
        raise HTTPException(404)
    url = BACKEND.copy_with(path=request.url.path, query=request.scope["query_string"] or None)
    headers = {"Content-Type": request.headers.get("content-type", "application/json")}
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=90) as client:
            result = await client.request(request.method, url, content=await request.body(), headers=headers)
    except httpx.RequestError as exc:
        raise HTTPException(502, "Researcher backend unavailable") from exc
    return Response(result.content, status_code=result.status_code,
                    headers={"Content-Type": result.headers.get("content-type", "application/json"),
                             "Cache-Control": "no-store"})
