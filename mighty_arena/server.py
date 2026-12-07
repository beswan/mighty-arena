"""Pure asyncio HTTP/1.1 + Server-Sent Events (SSE) server for Mighty Arena."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from .models import discover_models
from .orchestrator import MatchOrchestrator

logger = logging.getLogger(__name__)
STATIC_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
)
MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}
HTTP_REASONS = {
    200: "OK",
    400: "Bad Request",
    404: "Not Found",
    405: "Method Not Allowed",
    413: "Payload Too Large",
    500: "Internal Server Error",
}


class ArenaServer:
    def __init__(self, orchestrator: MatchOrchestrator) -> None:
        self.orch = orchestrator

    async def handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            req_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
            if not req_line:
                writer.close()
                return
            parts = req_line.decode("utf-8", errors="replace").strip().split(" ")
            if len(parts) < 2:
                writer.close()
                return
            method, path = parts[0].upper(), parts[1].split("?", 1)[0]

            headers: dict[str, str] = {}
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=10.0)
                if not line or line in (b"\r\n", b"\n"):
                    break
                decoded = line.decode("utf-8", errors="replace").strip()
                if ":" in decoded:
                    k, v = decoded.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            body = b""
            try:
                content_len = int(headers.get("content-length", "0") or "0")
            except ValueError:
                await self._send_json(writer, 400, {"error": "Invalid Content-Length"})
                return
            if content_len < 0:
                await self._send_json(writer, 400, {"error": "Invalid Content-Length"})
                return
            if content_len > 1_048_576:
                await self._send_json(writer, 413, {"error": "Payload too large"})
                return
            if content_len > 0:
                body = await asyncio.wait_for(reader.readexactly(content_len), timeout=10.0)

            await self._route(method, path, body, writer)
        except (asyncio.TimeoutError, ConnectionResetError, BrokenPipeError):
            pass
        except Exception:
            logger.exception("Unhandled error handling HTTP request")
            try:
                if not writer.is_closing():
                    await self._send_json(writer, 500, {"error": "Internal server error"})
            except Exception:
                pass
        finally:
            try:
                if not writer.is_closing():
                    writer.close()
                    await writer.wait_closed()
            except Exception as exc:
                logger.debug("Error closing HTTP writer: %s", exc)

    async def _route(
        self, method: str, path: str, body: bytes, writer: asyncio.StreamWriter
    ) -> None:
        if method == "GET" and path == "/api/events":
            await self._handle_sse(writer)
            return

        if method == "GET" and path == "/api/models":
            if not self.orch.models_catalog:
                self.orch.models_catalog = await discover_models()
            await self._send_json(
                writer, 200, {"models": [m.to_dict() for m in self.orch.models_catalog]}
            )
            return

        if method == "POST" and path == "/api/models/refresh":
            self.orch.models_catalog = await discover_models()
            await self._send_json(
                writer, 200, {"models": [m.to_dict() for m in self.orch.models_catalog]}
            )
            return

        if method == "GET" and path == "/api/state":
            await self._send_json(writer, 200, self.orch.get_public_state())
            return

        if method == "POST" and path == "/api/game/start":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                await self._send_json(writer, 400, {"error": "Invalid JSON body"})
                return
            if not isinstance(data, dict) or not isinstance(data.get("seats"), list):
                await self._send_json(writer, 400, {"error": "seats must be a list of 5 model IDs"})
                return
            seats = [str(s) for s in data["seats"]]
            ponder = bool(data.get("ponder_enabled", True))
            auto_next = bool(data.get("auto_next_game", True))
            raw_seed = data.get("seed", None)
            seed: int | None
            if raw_seed is None or raw_seed == "":
                seed = None
            elif isinstance(raw_seed, bool):
                await self._send_json(writer, 400, {"error": "seed must be an integer"})
                return
            else:
                try:
                    seed = int(raw_seed)
                except (TypeError, ValueError):
                    await self._send_json(writer, 400, {"error": "seed must be an integer"})
                    return
            if not self.orch.models_catalog:
                self.orch.models_catalog = await discover_models()
            try:
                await self.orch.start_match(
                    seats, ponder_enabled=ponder, auto_next_game=auto_next, seed=seed
                )
            except ValueError as exc:
                await self._send_json(writer, 400, {"error": str(exc)})
                return
            await self._send_json(writer, 200, {"ok": True, "match_seed": self.orch.match_seed})
            return

        if method == "POST" and path == "/api/game/pause":
            self.orch.pause()
            await self._send_json(writer, 200, {"ok": True})
            return

        if method == "POST" and path == "/api/game/resume":
            self.orch.resume()
            await self._send_json(writer, 200, {"ok": True})
            return

        if method == "POST" and path == "/api/game/stop":
            await self.orch.stop_match()
            await self._send_json(writer, 200, {"ok": True})
            return

        if method == "POST" and path == "/api/game/next":
            self.orch.trigger_next_game()
            await self._send_json(writer, 200, {"ok": True})
            return

        if method == "GET":
            rel = "index.html" if path == "/" else path.lstrip("/")
            if rel.startswith("static/"):
                rel = rel[len("static/") :]
            safe_path = os.path.abspath(os.path.join(STATIC_DIR, rel))
            if os.path.commonpath([STATIC_DIR, safe_path]) == STATIC_DIR and os.path.isfile(safe_path):
                ext = os.path.splitext(safe_path)[1]
                mime = MIME_TYPES.get(ext, "application/octet-stream")
                with open(safe_path, "rb") as f:
                    content = f.read()
                await self._send_raw(writer, 200, mime, content)
                return

        await self._send_json(writer, 404, {"error": "Not found"})

    async def _handle_sse(self, writer: asyncio.StreamWriter) -> None:
        header = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/event-stream; charset=utf-8\r\n"
            "Cache-Control: no-cache\r\n"
            "Connection: keep-alive\r\n"
            "Access-Control-Allow-Origin: *\r\n\r\n"
        )
        writer.write(header.encode("utf-8"))
        await writer.drain()

        q = self.orch.subscribe()
        try:
            init_payload = f"event: state_update\ndata: {json.dumps(self.orch.get_public_state(), ensure_ascii=False)}\n\n"
            writer.write(init_payload.encode("utf-8"))
            await writer.drain()

            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    writer.write(msg.encode("utf-8"))
                    await writer.drain()
                except asyncio.TimeoutError:
                    writer.write(b": keepalive\n\n")
                    await writer.drain()
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
            pass
        finally:
            self.orch.unsubscribe(q)

    @staticmethod
    async def _send_json(writer: asyncio.StreamWriter, code: int, obj: Any) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        await ArenaServer._send_raw(writer, code, "application/json; charset=utf-8", data)

    @staticmethod
    async def _send_raw(
        writer: asyncio.StreamWriter, code: int, content_type: str, data: bytes
    ) -> None:
        reason = HTTP_REASONS.get(code, "Error")
        header = (
            f"HTTP/1.1 {code} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(data)}\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Connection: close\r\n\r\n"
        )
        writer.write(header.encode("utf-8") + data)
        await writer.drain()
