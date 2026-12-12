"""JSON-RPC 2.0 client for controlling the Obscura headless browser via `obscura mcp`."""

from __future__ import annotations

import json
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import resolve_obscura_binary


class ObscuraError(RuntimeError):
    """Raised when Obscura fails to start, crashes, or returns a tool error."""


@dataclass
class ObscuraConfig:
    """Runtime options passed to the `obscura mcp` subprocess."""

    binary_path: Path | None = None
    stealth: bool = True
    allow_private_network: bool = False
    platform: str | None = None
    proxy: str | None = None
    user_agent: str | None = None
    obey_robots: bool = False
    identity: str | None = None
    call_timeout: float = 60.0


class ObscuraMCPClient:
    """Manages an `obscura mcp` stdio session and exposes typed browser automation methods."""

    def __init__(self, config: ObscuraConfig | None = None) -> None:
        self.config = config or ObscuraConfig()
        self.binary_path = resolve_obscura_binary(self.config.binary_path)
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._next_id = 1
        self._stderr_lines: list[str] = []
        self._stderr_thread: threading.Thread | None = None

    def __enter__(self) -> ObscuraMCPClient:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _build_command(self) -> list[str]:
        cmd = [str(self.binary_path), "mcp"]
        if self.config.stealth:
            cmd.append("--stealth")
        if self.config.allow_private_network:
            cmd.append("--allow-private-network")
        if self.config.obey_robots:
            cmd.append("--obey-robots")
        if self.config.platform:
            cmd.extend(["--platform", self.config.platform])
        if self.config.proxy:
            cmd.extend(["--proxy", self.config.proxy])
        if self.config.user_agent:
            cmd.extend(["--user-agent", self.config.user_agent])
        if self.config.identity:
            cmd.extend(["--identity", self.config.identity])
        return cmd

    def start(self) -> None:
        """Spawn the `obscura mcp` process and run the MCP initialize handshake."""
        if self._proc is not None and self._proc.poll() is None:
            return

        cmd = self._build_command()
        self._stderr_lines = []
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()

        init_result = self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "obscura-browser-agent", "version": "0.1.0"},
            },
        )
        if "serverInfo" not in init_result:
            raise ObscuraError(f"Unexpected initialize response from Obscura: {init_result}")

    def _drain_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        for line in self._proc.stderr:
            stripped = line.rstrip()
            if stripped:
                self._stderr_lines.append(stripped)
                if len(self._stderr_lines) > 50:
                    self._stderr_lines.pop(0)

    def close(self) -> None:
        """Terminate the Obscura MCP subprocess cleanly."""
        if self._proc is None:
            return
        try:
            if self._proc.poll() is None:
                try:
                    self.call_tool("browser_close", {})
                except Exception:
                    pass
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=2)
            for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
        finally:
            self._proc = None

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                raise ObscuraError(
                    "Obscura MCP process is not running. "
                    f"Recent stderr: {' | '.join(self._stderr_lines[-5:])}"
                )
            assert self._proc.stdin is not None and self._proc.stdout is not None

            req_id = self._next_id
            self._next_id += 1
            payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
            if params is not None:
                payload["params"] = params

            self._proc.stdin.write(json.dumps(payload) + "\n")
            self._proc.stdin.flush()

            result_holder: dict[str, Any] = {}
            error_holder: dict[str, BaseException] = {}

            def _read_line() -> None:
                try:
                    while True:
                        assert self._proc is not None and self._proc.stdout is not None
                        line = self._proc.stdout.readline()
                        if not line:
                            raise ObscuraError(
                                "Obscura MCP closed stdout unexpectedly. "
                                f"Stderr: {' | '.join(self._stderr_lines[-5:])}"
                            )
                        line = line.strip()
                        if not line:
                            continue
                        msg = json.loads(line)
                        if msg.get("id") == req_id:
                            result_holder["msg"] = msg
                            return
                except BaseException as exc:
                    error_holder["err"] = exc

            reader = threading.Thread(target=_read_line, daemon=True)
            reader.start()
            reader.join(timeout=self.config.call_timeout)
            if reader.is_alive():
                raise ObscuraError(
                    f"Timed out after {self.config.call_timeout}s waiting for Obscura '{method}'."
                )
            if "err" in error_holder:
                raise error_holder["err"]

            msg = result_holder["msg"]
            if "error" in msg:
                raise ObscuraError(f"Obscura RPC error on {method}: {msg['error']}")
            return msg.get("result", {})

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> str:
        """Invoke an Obscura MCP tool and return its text output."""
        result = self._rpc(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
        )
        content_blocks = result.get("content", [])
        text_parts = [
            block.get("text", "")
            for block in content_blocks
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        text = "\n".join(part for part in text_parts if part)
        if result.get("isError"):
            raise ObscuraError(text or f"Obscura tool '{name}' failed.")
        return text

    # Convenience typed wrappers around Obscura MCP tools

    def navigate(self, url: str, wait_until: str = "load") -> str:
        return self.call_tool("browser_navigate", {"url": url, "waitUntil": wait_until})

    def snapshot(self, max_chars: int = 6000) -> str:
        return self.call_tool("browser_snapshot", {"max_chars": max_chars})

    def markdown(self, max_chars: int = 8000) -> str:
        return self.call_tool("browser_markdown", {"max_chars": max_chars})

    def links(self, internal_only: bool = True, limit: int = 100) -> list[dict[str, str]]:
        raw = self.call_tool(
            "browser_links", {"internal_only": internal_only, "limit": limit}
        )
        if not raw or raw.strip() == "No links found.":
            return []
        parsed: list[dict[str, str]] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    parsed.append(obj)
            except json.JSONDecodeError:
                continue
        return parsed

    def interactive_elements(self, limit: int = 100) -> str:
        return self.call_tool("browser_interactive_elements", {"limit": limit})

    def click(self, ref: str | None = None, selector: str | None = None) -> str:
        args: dict[str, Any] = {}
        if ref:
            args["ref"] = ref
        elif selector:
            args["selector"] = selector
        else:
            raise ValueError("Provide either 'ref' or 'selector' to click().")
        return self.call_tool("browser_click", args)

    def fill(self, value: str, ref: str | None = None, selector: str | None = None) -> str:
        args: dict[str, Any] = {"value": value}
        if ref:
            args["ref"] = ref
        elif selector:
            args["selector"] = selector
        else:
            raise ValueError("Provide either 'ref' or 'selector' to fill().")
        return self.call_tool("browser_fill", args)

    def press_key(self, key: str, selector: str | None = None) -> str:
        args: dict[str, Any] = {"key": key}
        if selector:
            args["selector"] = selector
        return self.call_tool("browser_press_key", args)

    def select_option(self, selector: str, value: str) -> str:
        return self.call_tool("browser_select_option", {"selector": selector, "value": value})

    def evaluate(self, expression: str, timeout_ms: int = 8000) -> Any:
        raw = self.call_tool(
            "browser_evaluate", {"expression": expression, "timeoutMs": timeout_ms}
        )
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    def scroll(self, direction: str = "down", amount: int | None = None) -> str:
        args: dict[str, Any] = {"direction": direction}
        if amount and amount > 0:
            args["amount"] = amount
        return self.call_tool("browser_scroll", args)

    def search(self, query: str, limit: int = 10, context_chars: int = 120) -> str:
        return self.call_tool(
            "browser_search",
            {"query": query, "limit": limit, "context_chars": context_chars},
        )

    def wait_for(
        self,
        selector: str | None = None,
        text: str | None = None,
        timeout: int = 15,
    ) -> str:
        if selector:
            return self.call_tool("browser_wait_for", {"selector": selector, "timeout": timeout})
        if text:
            return self.call_tool("browser_wait_for_text", {"text": text, "timeout": timeout})
        raise ValueError("Provide either 'selector' or 'text' to wait_for().")

    def extract(self, schema: dict[str, str]) -> Any:
        raw = self.call_tool("browser_extract", {"schema": schema})
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    def back(self) -> str:
        return self.call_tool("browser_back", {})
