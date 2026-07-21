from __future__ import annotations

import base64
import binascii
import hashlib
import json
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from pdf_linux_engine.service import MAX_ASSET_BYTES, MAX_DOCUMENT_BYTES, LinuxEngineService


class LinuxEngineHttpServer(ThreadingHTTPServer):
    service: LinuxEngineService

    def __init__(self, address: tuple[str, int], service: LinuxEngineService) -> None:
        super().__init__(address, LinuxEngineRequestHandler)
        self.service = service


class LinuxEngineRequestHandler(BaseHTTPRequestHandler):
    server: LinuxEngineHttpServer

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._cors_headers()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: C901, PLR0912 - route matching is intentionally explicit.
        try:
            parsed = urlparse(self.path)
            parts = [part for part in parsed.path.split("/") if part]
            query = parse_qs(parsed.query)
            if parts == ["health"]:
                self._json({"ok": True})
                return
            if parts == ["v1", "capabilities"]:
                self._json(self.server.service.capabilities())
                return
            if len(parts) == 3 and parts[:2] == ["v1", "documents"]:
                self._json(self.server.service.get_document(parts[2]))
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "text-runs":
                page_index = int(query.get("pageIndex", ["0"])[0])
                self._json(self.server.service.get_text_runs(parts[2], page_index))
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "model":
                page_values = query.get("pageIndex")
                page_indexes = None if page_values is None else [int(value) for value in page_values]
                self._json(self.server.service.get_document_model(parts[2], page_indexes))
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "text":
                page_raw = query.get("pageIndex", [None])[0]
                page_index = None if page_raw is None else int(page_raw)
                self._json({"text": self.server.service.extract_text(parts[2], page_index)})
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "render":
                page_index = int(query.get("pageIndex", ["0"])[0])
                scale = float(query.get("scale", ["1"])[0])
                rgba, width, height = self.server.service.render_page(parts[2], page_index, scale)
                self._bytes(
                    rgba,
                    "application/octet-stream",
                    extra_headers={"X-Render-Height": str(height), "X-Render-Width": str(width)},
                )
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "pdf":
                self._bytes(self.server.service.save_document(parts[2]), "application/pdf")
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "inspection":
                self._json(self.server.service.inspect_document(parts[2]))
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "verification":
                self._json(self.server.service.verify_document(parts[2]))
                return
            if len(parts) == 3 and parts[:2] == ["v1", "jobs"]:
                self._json(self.server.service.get_job(parts[2]))
                return
            if len(parts) == 4 and parts[:2] == ["v1", "jobs"] and parts[3] == "ocr-words":
                self._bytes(self.server.service.get_job_ocr_words(parts[2]), "application/x-ndjson; charset=utf-8")
                return
            if len(parts) == 4 and parts[:2] == ["v1", "jobs"] and parts[3] == "events":
                after = int(query.get("after", ["-1"])[0])
                if "text/event-stream" in self.headers.get("Accept", ""):
                    self._event_stream(parts[2], after=after)
                else:
                    self._json(self.server.service.get_job_events(parts[2], after=after))
                return
            self._error(HTTPStatus.NOT_FOUND, "not_found", f"No route for {parsed.path}")
        except Exception as error:
            self._exception(error)

    def do_POST(self) -> None:  # noqa: C901 - route matching is intentionally explicit.
        try:
            parsed = urlparse(self.path)
            parts = [part for part in parsed.path.split("/") if part]
            if parts == ["v1", "assets"]:
                length = self._content_length()
                if length > MAX_ASSET_BYTES:
                    self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "asset_too_large", "Asset exceeds engine limit")
                    return
                source = self.rfile.read(length)
                self._verify_sha256(source)
                name = unquote(self.headers.get("X-Asset-Name", "asset.bin"))
                media_type = self.headers.get("Content-Type", "application/octet-stream")
                asset_id = self.headers.get("X-Asset-ID")
                self._json(
                    self.server.service.create_asset(source, name, media_type, asset_id=asset_id),
                    status=HTTPStatus.CREATED,
                )
                return
            if parts == ["v1", "documents"]:
                length = self._content_length()
                if length > MAX_DOCUMENT_BYTES:
                    self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "document_too_large", "PDF exceeds engine limit")
                    return
                source = self.rfile.read(length)
                self._verify_sha256(source)
                name = unquote(self.headers.get("X-Document-Name", "document.pdf"))
                password = self._document_password()
                document_id = self.headers.get("X-Document-ID")
                self._json(
                    self.server.service.create_document(
                        source,
                        name,
                        document_id=document_id,
                        password=password,
                    ),
                    status=HTTPStatus.CREATED,
                )
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "restore":
                length = self._content_length()
                source_length = self._integer_header("X-Source-Length")
                current_length = self._integer_header("X-Current-Length")
                if source_length > MAX_DOCUMENT_BYTES or current_length > MAX_DOCUMENT_BYTES:
                    self._error(
                        HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                        "document_too_large",
                        "Restored PDF source or current revision exceeds engine limit",
                    )
                    return
                if length != source_length + current_length:
                    raise ValueError("Restore body length does not match source and current lengths")
                payload = self.rfile.read(length)
                source = payload[:source_length]
                current = payload[source_length:]
                self._verify_sha256(source, header="X-Source-SHA256")
                self._verify_sha256(current, header="X-Current-SHA256")
                name = unquote(self.headers.get("X-Document-Name", "document.pdf"))
                revision = self._integer_header("X-Revision", minimum=0)
                self._json(
                    self.server.service.restore_document(
                        source,
                        current,
                        name,
                        document_id=parts[2],
                        revision=revision,
                    ),
                    status=HTTPStatus.CREATED,
                )
                return
            if len(parts) == 4 and parts[:2] == ["v1", "documents"] and parts[3] == "jobs":
                request = self._read_json()
                if request.get("documentId") != parts[2]:
                    raise ValueError("Request documentId does not match the route")
                wait = parse_qs(parsed.query).get("wait", ["0"])[0] == "1"
                status = HTTPStatus.CREATED if wait else HTTPStatus.ACCEPTED
                self._json(self.server.service.submit(request, wait=wait), status=status)
                return
            self._error(HTTPStatus.NOT_FOUND, "not_found", f"No route for {parsed.path}")
        except Exception as error:
            self._exception(error)

    def do_DELETE(self) -> None:
        try:
            parts = [part for part in urlparse(self.path).path.split("/") if part]
            if len(parts) == 3 and parts[:2] == ["v1", "assets"]:
                self.server.service.close_asset(parts[2])
                self.send_response(HTTPStatus.NO_CONTENT)
                self._cors_headers()
                self.end_headers()
                return
            if len(parts) == 3 and parts[:2] == ["v1", "documents"]:
                self.server.service.close_document(parts[2])
                self.send_response(HTTPStatus.NO_CONTENT)
                self._cors_headers()
                self.end_headers()
                return
            if len(parts) == 3 and parts[:2] == ["v1", "jobs"]:
                self._json(self.server.service.cancel_job(parts[2]))
                return
            self._error(HTTPStatus.NOT_FOUND, "not_found", f"No route for {self.path}")
        except Exception as error:
            self._exception(error)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        del format, args

    def _content_length(self) -> int:
        value = self.headers.get("Content-Length")
        if value is None:
            raise ValueError("Content-Length is required")
        parsed = int(value)
        if parsed < 1:
            raise ValueError("Content-Length must be at least one")
        return parsed

    def _integer_header(self, name: str, *, minimum: int = 1) -> int:
        value = self.headers.get(name)
        if value is None:
            message = f"{name} is required"
            raise ValueError(message)
        parsed = int(value)
        if parsed < minimum:
            message = f"{name} must be at least {minimum}"
            raise ValueError(message)
        return parsed

    def _verify_sha256(self, value: bytes, *, header: str = "X-Content-SHA256") -> None:
        expected = self.headers.get(header)
        if expected is None:
            if self.server.service.execution == "hosted-service":
                message = f"{header} is required for hosted uploads"
                raise ValueError(message)
            return
        normalized = expected.lower()
        if len(normalized) != 64 or any(character not in "0123456789abcdef" for character in normalized):
            message = f"{header} must be a lowercase SHA-256 digest"
            raise ValueError(message)
        if hashlib.sha256(value).hexdigest() != normalized:
            message = f"{header} does not match the upload body"
            raise ValueError(message)

    def _read_json(self) -> dict[str, Any]:
        value = json.loads(self.rfile.read(self._content_length()))
        if not isinstance(value, dict):
            raise ValueError("JSON body must be an object")
        return value

    def _document_password(self) -> str | None:
        authorization = self.headers.get("Authorization")
        if authorization is None:
            return None
        scheme, separator, token = authorization.partition(" ")
        if separator != " " or scheme != "PDF-Password" or not token:
            raise ValueError("Unsupported document authorization scheme")
        try:
            return base64.b64decode(token, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as error:
            raise ValueError("Document password authorization is malformed") from error

    def _json(self, value: object, *, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(status)
        self._cors_headers()
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _bytes(self, value: bytes, content_type: str, *, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(HTTPStatus.OK)
        self._cors_headers()
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Length", str(len(value)))
        self.send_header("Content-Type", content_type)
        for name, header_value in (extra_headers or {}).items():
            self.send_header(name, header_value)
        self.end_headers()
        try:
            self.wfile.write(value)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _error(self, status: HTTPStatus, code: str, message: str) -> None:
        self._json({"error": {"code": code, "message": message}}, status=status)

    def _event_stream(self, job_id: str, *, after: int) -> None:
        self.send_response(HTTPStatus.OK)
        self._cors_headers()
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()
        sequence = after
        while True:
            events = self.server.service.get_job_events(job_id, after=sequence)
            for event in events:
                body = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                self.wfile.write(f"id: {event['sequence']}\ndata: {body}\n\n".encode())
                self.wfile.flush()
                sequence = int(event["sequence"])
            job = self.server.service.get_job(job_id)
            if job["status"] in {"canceled", "failed", "succeeded"}:
                return
            time.sleep(0.05)

    def _exception(self, error: Exception) -> None:
        if isinstance(error, KeyError):
            self._error(HTTPStatus.NOT_FOUND, "not_found", str(error))
            return
        if isinstance(error, (TypeError, ValueError)):
            self._error(HTTPStatus.BAD_REQUEST, "invalid_request", str(error))
            return
        self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", str(error))

    def _cors_headers(self) -> None:
        self.send_header(
            "Access-Control-Allow-Headers",
            "Authorization, Content-Type, X-Asset-ID, X-Asset-Name, X-Content-SHA256, "
            "X-Current-Length, X-Current-SHA256, X-Document-ID, X-Document-Name, X-Revision, "
            "X-Source-Length, X-Source-SHA256",
        )
        self.send_header("Access-Control-Allow-Methods", "DELETE, GET, OPTIONS, POST")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Expose-Headers", "X-Render-Height, X-Render-Width")


def serve(service: LinuxEngineService, host: str, port: int) -> None:
    server = LinuxEngineHttpServer((host, port), service)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        service.shutdown()
