from __future__ import annotations

import hashlib
import http.client
import json
import threading
from pathlib import Path
from typing import Any

from pdf_linux_engine.http import LinuxEngineHttpServer
from pdf_linux_engine.service import LinuxEngineService

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONTROL_PDF = REPOSITORY_ROOT / "experiments/fixtures/control/control_source.pdf"


def _request(
    connection: http.client.HTTPConnection,
    path: str,
    body: bytes,
    headers: dict[str, str],
) -> tuple[int, dict[str, Any]]:
    connection.request("POST", path, body=body, headers=headers)
    response = connection.getresponse()
    payload = json.loads(response.read())
    assert isinstance(payload, dict)
    return response.status, payload


def test_hosted_http_adapter_preserves_control_plane_ids_hashes_and_restore_state() -> None:
    service = LinuxEngineService(execution="hosted-service")
    server = LinuxEngineHttpServer(("127.0.0.1", 0), service)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host = server.server_address[0]
    port = server.server_address[1]
    assert isinstance(host, str)
    assert isinstance(port, int)
    connection = http.client.HTTPConnection(host, port, timeout=10)
    source = CONTROL_PDF.read_bytes()
    sha256 = hashlib.sha256(source).hexdigest()
    try:
        connection.request("GET", "/health")
        health_response = connection.getresponse()
        assert health_response.status == 200
        assert health_response.getheader("Cache-Control") == "private, no-store"
        health_response.read()

        status, loaded = _request(
            connection,
            "/v1/documents",
            source,
            {
                "Content-Length": str(len(source)),
                "Content-Type": "application/pdf",
                "X-Content-SHA256": sha256,
                "X-Document-ID": "hosted-document",
                "X-Document-Name": "hosted-control.pdf",
            },
        )
        assert status == 201
        assert loaded["id"] == "hosted-document"

        asset = b"hosted asset"
        asset_sha256 = hashlib.sha256(asset).hexdigest()
        status, created_asset = _request(
            connection,
            "/v1/assets",
            asset,
            {
                "Content-Length": str(len(asset)),
                "Content-Type": "text/plain",
                "X-Asset-ID": "hosted-asset",
                "X-Asset-Name": "note.txt",
                "X-Content-SHA256": asset_sha256,
            },
        )
        assert status == 201
        assert created_asset["id"] == "hosted-asset"

        status, restored = _request(
            connection,
            "/v1/documents/hosted-document/restore",
            source + source,
            {
                "Content-Length": str(len(source) * 2),
                "Content-Type": "application/octet-stream",
                "X-Current-Length": str(len(source)),
                "X-Current-SHA256": sha256,
                "X-Document-Name": "hosted-control.pdf",
                "X-Revision": "4",
                "X-Source-Length": str(len(source)),
                "X-Source-SHA256": sha256,
            },
        )
        assert status == 201
        assert restored["id"] == "hosted-document"
        assert restored["revision"] == 4

        status, error = _request(
            connection,
            "/v1/assets",
            asset,
            {
                "Content-Length": str(len(asset)),
                "Content-Type": "text/plain",
                "X-Asset-ID": "missing-hash",
                "X-Asset-Name": "note.txt",
            },
        )
        assert status == 400
        assert error["error"]["code"] == "invalid_request"
        assert "X-Content-SHA256 is required" in error["error"]["message"]
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        service.shutdown()
        thread.join(timeout=5)
