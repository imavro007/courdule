"""Supervision of the Node/Tesseract-WASM OCR sidecar (JSON-lines over stdio)."""

from __future__ import annotations

import contextlib
import json
import logging
import queue
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from app.pipeline.ocr.base import OcrEngineError

logger = logging.getLogger(__name__)


class NodeSidecar:
    """One long-lived Node process, serialised requests, timeout-aware reads."""

    def __init__(
        self,
        worker_dir: Path,
        node_binary: str = "node",
        default_timeout: float = 180.0,
    ) -> None:
        self.worker_dir = Path(worker_dir)
        self.node_binary = node_binary
        self.default_timeout = default_timeout
        self._process: subprocess.Popen[str] | None = None
        self._responses: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=128)
        self._lock = threading.RLock()
        self._counter = 0
        self._stderr_tail: deque[str] = deque(maxlen=80)
        self._reader: threading.Thread | None = None
        self._stderr_reader: threading.Thread | None = None
        self._started_at: float = 0.0

    # ---- lifecycle -----------------------------------------------------
    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self, timeout: float = 90.0) -> None:
        with self._lock:
            if self.running:
                return
            self._spawn()
            self._request_raw({"cmd": "ping"}, timeout=timeout)

    def _spawn(self) -> None:
        script = self.worker_dir / "worker.mjs"
        if not script.exists():
            raise OcrEngineError(f"OCR sidecar not found at {script}")
        node_modules = self.worker_dir / "node_modules"
        if not node_modules.exists():
            raise OcrEngineError(
                "OCR sidecar dependencies are missing. Run `npm ci` in backend/ocr_worker."
            )
        logger.info("starting OCR sidecar: %s %s", self.node_binary, script)
        self._responses = queue.Queue(maxsize=128)
        try:
            self._process = subprocess.Popen(
                [self.node_binary, str(script)],
                cwd=str(self.worker_dir),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                encoding="utf-8",
            )
        except FileNotFoundError as exc:
            raise OcrEngineError(
                f"Node.js runtime '{self.node_binary}' not found. Install Node 18+ or set NODE_BINARY."
            ) from exc
        self._started_at = time.time()
        self._reader = threading.Thread(target=self._read_stdout, daemon=True, name="ocr-stdout")
        self._reader.start()
        self._stderr_reader = threading.Thread(target=self._read_stderr, daemon=True, name="ocr-stderr")
        self._stderr_reader.start()

    def _read_stdout(self) -> None:
        assert self._process and self._process.stdout
        try:
            for line in self._process.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    logger.debug("sidecar emitted non-JSON line: %s", line[:200])
                    continue
                while True:
                    try:
                        self._responses.put(payload, timeout=1.0)
                        break
                    except queue.Full:  # pragma: no cover - consumer died
                        return
        except (ValueError, OSError):  # pragma: no cover - process torn down
            pass
        finally:
            with contextlib.suppress(queue.Full):
                self._responses.put_nowait(None)

    def _read_stderr(self) -> None:
        assert self._process and self._process.stderr
        try:
            for line in self._process.stderr:
                line = line.rstrip()
                if not line:
                    continue
                self._stderr_tail.append(line)
                logger.debug("[ocr-sidecar] %s", line)
        except (ValueError, OSError):  # pragma: no cover
            pass

    def stop(self) -> None:
        with self._lock:
            process, self._process = self._process, None
            if process is None:
                return
            try:
                if process.stdin:
                    process.stdin.write(json.dumps({"id": -1, "cmd": "shutdown"}) + "\n")
                    process.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    if stream:
                        stream.close()
                except OSError:  # pragma: no cover
                    pass
            logger.info("OCR sidecar stopped")

    # ---- requests ------------------------------------------------------
    def request(self, payload: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        with self._lock:
            if not self.running:
                self.start()
            return self._request_raw(payload, timeout=timeout or self.default_timeout)

    def _request_raw(self, payload: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        timeout = timeout or self.default_timeout
        process = self._process
        if process is None or process.stdin is None:
            raise OcrEngineError("OCR sidecar is not running")
        self._counter += 1
        request_id = self._counter
        message = {"id": request_id, **payload}
        try:
            process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            self.stop()
            raise OcrEngineError(f"OCR sidecar write failed: {exc}") from exc

        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                self.stop()
                raise OcrEngineError(f"OCR sidecar timed out after {timeout:.0f}s")
            try:
                response = self._responses.get(timeout=min(remaining, 5.0))
            except queue.Empty:
                if not self.running:
                    self.stop()
                    raise OcrEngineError(
                        self._failure_message("OCR sidecar exited unexpectedly")
                    ) from None
                continue
            if response is None:
                self.stop()
                raise OcrEngineError(self._failure_message("OCR sidecar closed its output"))
            if response.get("id") != request_id:
                continue  # stale response from a killed request
            if not response.get("ok", False):
                error = response.get("error") or {}
                raise OcrEngineError(
                    f"{error.get('code', 'ocr_failed')}: {error.get('message', 'unknown OCR error')}"
                )
            return response

    def _failure_message(self, prefix: str) -> str:
        tail = "\n".join(list(self._stderr_tail)[-8:]).strip()
        return f"{prefix}{': ' + tail if tail else ''}"

    def stderr_tail(self) -> str:
        return "\n".join(list(self._stderr_tail)[-20:])
