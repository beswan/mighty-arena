"""Dynamic model discovery (opencode + antigravity/agy + mock) and async runner."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
from dataclasses import asdict, dataclass
from typing import Any

logger = logging.getLogger(__name__)


def _resolve_binary(env_var: str, cmd_name: str, fallback_rel_home: str) -> str:
    """Resolve external CLI binary path via env var, PATH, then user home fallback."""
    env_val = os.environ.get(env_var, "").strip()
    if env_val:
        return os.path.expanduser(env_val)
    found = shutil.which(cmd_name)
    if found:
        return found
    return os.path.expanduser(fallback_rel_home)


OPENCODE_BIN = _resolve_binary("OPENCODE_BIN", "opencode", "~/.opencode/bin/opencode")
AGY_BIN = _resolve_binary("AGY_BIN", "agy", "~/.local/bin/agy")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
AGY_LINE_RE = re.compile(r"^([a-z0-9][a-z0-9\-_.]+)(?:\t+|\s{2,})(.+)$")


@dataclass
class ModelInfo:
    id: str
    provider: str  # "opencode", "antigravity", "mock"
    raw_id: str
    label: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_json(text: str) -> dict[str, Any] | None:
    """Extract the outermost JSON object from model output."""
    if not text:
        return None
    cleaned = text.strip()
    # Strip markdown code fences if present
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    start = cleaned.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(cleaned[start : i + 1])
                        if isinstance(obj, dict):
                            return obj
                    except json.JSONDecodeError:
                        return None
    return None


async def _run_cmd(cmd: list[str], timeout: float = 15.0) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except (FileNotFoundError, PermissionError, OSError) as exc:
        logger.debug("CLI binary unavailable (%s): %s", cmd[0], exc)
        return ""
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        out_str = stdout.decode("utf-8", errors="replace")
        err_str = stderr.decode("utf-8", errors="replace")
        if proc.returncode not in (0, None):
            logger.warning(
                "Command %s exited with code %s: %s",
                cmd[0],
                proc.returncode,
                err_str.strip()[:200],
            )
        return out_str
    except asyncio.TimeoutError:
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass
        logger.warning("Command %s timed out after %.1fs", cmd[0], timeout)
        return ""
    except asyncio.CancelledError:
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass
        raise


async def discover_models() -> list[ModelInfo]:
    """Discover all available models from opencode, antigravity (agy), and built-in mock."""
    models: list[ModelInfo] = [
        ModelInfo(
            id="mock:heuristic",
            provider="mock",
            raw_id="heuristic",
            label="Built-in Heuristic Bot (Fast Test)",
        ),
        ModelInfo(
            id="mock:omniscient",
            provider="mock",
            raw_id="omniscient",
            label="Omniscient Optimal Bot (전패열람 최선)",
        ),
        ModelInfo(
            id="mock:xiao",
            provider="mock",
            raw_id="xiao",
            label="Mighty Network Xiao Bot (클래식)",
        ),
    ]

    opencode_task = asyncio.create_task(_run_cmd([OPENCODE_BIN, "models"], timeout=15.0))
    agy_task = asyncio.create_task(_run_cmd([AGY_BIN, "models"], timeout=15.0))
    oc_out, agy_out = await asyncio.gather(opencode_task, agy_task)

    for line in oc_out.splitlines():
        line = ANSI_RE.sub("", line).strip()
        if "/" in line and not line.startswith("Error"):
            models.append(
                ModelInfo(
                    id=f"opencode:{line}",
                    provider="opencode",
                    raw_id=line,
                    label=line,
                )
            )

    for raw_line in agy_out.splitlines():
        # Spinner frames use \r; take the final segment after \r
        seg = raw_line.split("\r")[-1]
        seg = ANSI_RE.sub("", seg).strip()
        m = AGY_LINE_RE.match(seg)
        if m:
            mid, label = m.group(1).strip(), m.group(2).strip()
            models.append(
                ModelInfo(
                    id=f"agy:{mid}",
                    provider="antigravity",
                    raw_id=mid,
                    label=label,
                )
            )

    return models


class ModelRunner:
    """Async subprocess runner for opencode and antigravity models."""

    async def call(
        self, model_id: str, prompt: str, timeout_sec: float, session_id: str | None = None
    ) -> tuple[str, str | None]:
        if model_id.startswith("opencode:"):
            raw_id = model_id.split(":", 1)[1]
            run_model = raw_id if "#" in raw_id else f"{raw_id}#low"
            cmd = [
                OPENCODE_BIN,
                "run",
                "-m",
                run_model,
                "--format",
                "json",
            ]
            if session_id:
                cmd.extend(["--session", session_id])
            cmd.append(prompt)
            raw_out = await self._exec_with_timeout(cmd, timeout_sec)
            text, parsed_sid = self._parse_opencode_ndjson_with_sid(raw_out)
            return text, parsed_sid or session_id

        if model_id.startswith("agy:"):
            raw_id = model_id.split(":", 1)[1]
            cmd = [
                AGY_BIN,
                "-p",
                prompt,
                "--model",
                raw_id,
                "--output-format",
                "json",
                "--disable-slash-commands",
            ]
            if session_id:
                cmd.extend(["--conversation", session_id])
            raw_out = await self._exec_with_timeout(cmd, timeout_sec)
            text, parsed_cid = self._parse_agy_json_with_cid(raw_out)
            return text, parsed_cid or session_id

        raise ValueError(f"Unsupported model_id: {model_id}")

    async def _exec_with_timeout(self, cmd: list[str], timeout_sec: float) -> str:
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except (FileNotFoundError, PermissionError, OSError) as exc:
            logger.error("Model CLI binary unavailable (%s): %s", cmd[0], exc)
            raise RuntimeError(f"Model binary unavailable: {cmd[0]}") from exc
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
            out_str = stdout.decode("utf-8", errors="replace")
            err_str = stderr.decode("utf-8", errors="replace")
            if proc.returncode not in (0, None):
                logger.warning(
                    "Model CLI %s exited with code %s: %s",
                    cmd[0],
                    proc.returncode,
                    err_str.strip()[:300],
                )
                if not out_str.strip():
                    raise RuntimeError(
                        f"CLI exited with code {proc.returncode}: {err_str.strip()[:200]}"
                    )
            if not out_str.strip() and err_str:
                return err_str
            return out_str
        except (asyncio.TimeoutError, asyncio.CancelledError):
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass
            raise

    @staticmethod
    def _parse_opencode_ndjson_with_sid(raw: str) -> tuple[str, str | None]:
        texts: list[str] = []
        sid: str | None = None
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not sid and isinstance(obj.get("sessionID"), str):
                sid = obj["sessionID"]
            if obj.get("type") == "text":
                part = obj.get("part") or {}
                if isinstance(part.get("text"), str):
                    texts.append(part["text"])
        return ("\n".join(texts) if texts else raw), sid

    @staticmethod
    def _parse_agy_json_with_cid(raw: str) -> tuple[str, str | None]:
        try:
            obj = json.loads(raw.strip())
            if isinstance(obj, dict):
                cid = obj.get("conversation_id") if isinstance(obj.get("conversation_id"), str) else None
                resp = obj.get("response") if isinstance(obj.get("response"), str) else raw
                return resp, cid
        except json.JSONDecodeError:
            pass
        return raw, None
