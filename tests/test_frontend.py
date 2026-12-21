from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from web.frontend import app


def test_shared_backend():
    with TestClient(app) as ui, patch.object(httpx.AsyncClient, "request") as send:
        assert "director.svg" in ui.get("/").text
        assert ui.get("/static/workspace.js").is_success
        assert ui.get("/other").status_code == 404
        send.assert_not_called()
        send.return_value = httpx.Response(200, json={"runs": [{"id": "known"}]})
        for path in ("/runs", "/api/runs?limit=500", "/workspace/runs?live=true"):
            assert ui.get(path).json()["runs"][0]["id"] == "known"
            assert str(send.call_args.args[1]) == "http://127.0.0.1:8090" + path
        send.return_value = httpx.Response(409, json={"detail": "conflict"})
        assert ui.post("/runs/item/ask", content=b"{}").status_code == 409
        assert send.call_args.args[0] == "POST"
        assert send.call_args.kwargs["content"] == b"{}"
        send.side_effect = httpx.ConnectError("offline")
        assert ui.get("/workspace/runs").status_code == 502
