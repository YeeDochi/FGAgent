"""The tools of `harness.tools` over the Model Context Protocol: JSON-RPC 2.0 on stdin and stdout, one message per line.

    python -m harness.mcp_server --config harness_config.json             # dry run: looks at the screen, never taps
    python -m harness.mcp_server --config harness_config.json --execute   # taps the device

Start it in the project folder. For Claude Code, in `.mcp.json` there:

    {"mcpServers": {"fgo": {"command": ".venv/Scripts/python.exe", "args": ["-m", "harness.mcp_server", "--execute"]}}}

Uses nothing beyond the standard library. Tools run one at a time, so a long one such as run_farm also holds up the answers
to later messages. The log goes to stderr.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from typing import Any, BinaryIO

from .config import ConfigError
from .tools import TOOL_SCHEMAS, FGOToolbox

log = logging.getLogger("harness")

# Versions with an `initialize` handshake, newest first. Newer clients probe with `server/discover` and fall back to the
# handshake when that method is unknown.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "fgagent-harness", "version": "1.0.0"}
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class McpServer:
    def __init__(self, toolbox: FGOToolbox) -> None:
        self.toolbox = toolbox
        self.methods = {"initialize": self._initialize, "ping": lambda params: {}, "tools/list": self._list_tools,
                        "tools/call": self._call_tool}

    # -- methods -------------------------------------------------------------------------------
    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        wanted = params.get("protocolVersion")
        mode = ("This is a dry run: tools read the screen, but only report what they would tap." if self.toolbox.dry_run
                else "Tools tap the real game.")
        return {
            "protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
            "instructions": f"Plays Fate/Grand Order. {mode} Call get_screen_state first and after every step that changes the "
                            "screen. All indexes count from 0.",
        }

    def _list_tools(self, params: dict[str, Any]) -> dict[str, Any]:
        return {"tools": TOOL_SCHEMAS}

    def _call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        name, arguments = params.get("name"), params.get("arguments")
        if not isinstance(name, str):
            raise RpcError(INVALID_PARAMS, "tools/call needs the name of a tool")
        if arguments is not None and not isinstance(arguments, dict):
            raise RpcError(INVALID_PARAMS, "The arguments of a tool must be an object")
        result = self.toolbox.call(name, arguments or {})
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "isError": not result["ok"]}

    # -- JSON-RPC ------------------------------------------------------------------------------
    def handle(self, message: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
        """Answer a message, or a batch of them. None if there is nothing to answer."""
        if isinstance(message, list) and message:
            return [answer for m in message if (answer := self._handle_one(m)) is not None] or None
        return self._handle_one(message)

    def _handle_one(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, INVALID_REQUEST, "Not a JSON-RPC 2.0 message")
        if "method" not in message and ("result" in message or "error" in message):
            return None  # an answer, but this server never asks anything
        request_id, method, params = message.get("id"), message.get("method"), message.get("params", {})
        if not isinstance(method, str):
            return _error(None, INVALID_REQUEST, "The method is missing")
        if "id" not in message:
            return None  # a notification such as notifications/initialized. None of them starts a tool
        if isinstance(request_id, bool) or not isinstance(request_id, (str, int, float)):
            return _error(None, INVALID_REQUEST, "The id must be a string or a number")
        try:
            if method not in self.methods:
                raise RpcError(METHOD_NOT_FOUND, f"Unknown method: {method}")
            if not isinstance(params, dict):
                raise RpcError(INVALID_PARAMS, "params must be an object")
            return {"jsonrpc": "2.0", "id": request_id, "result": self.methods[method](params)}
        except RpcError as exc:
            return _error(request_id, exc.code, str(exc))
        except Exception as exc:
            log.exception("%s failed", method)
            return _error(request_id, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")

    def serve(self, reader: BinaryIO, writer: BinaryIO) -> None:
        """Answer messages until `reader` ends."""
        for line in reader:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except (ValueError, RecursionError) as exc:
                answer: Any = _error(None, PARSE_ERROR, f"Not valid JSON: {exc}")
            else:
                answer = self.handle(message)
            if answer is not None:
                writer.write(json.dumps(answer).encode("ascii") + b"\n")
                writer.flush()


def claim_stdio() -> tuple[BinaryIO, BinaryIO]:
    """Take stdin and stdout for the protocol alone, and give everything else an empty stdin and stderr as its stdout.

    adb would otherwise read the stdin it inherits and swallow requests, and anything printed would end up in the answers.
    """
    sys.stdout.flush()
    reader, writer = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    os.dup2(2, 1)
    return reader, writer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness.mcp_server", description="MCP server for playing FGO, on stdin and stdout")
    parser.add_argument("--config", default="harness_config.json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="Actually tap the device")
    mode.add_argument("--dry-run", action="store_true", help="Only report the taps (default)")
    args = parser.parse_args(argv)
    try:
        toolbox = FGOToolbox(args.config, dry_run=not args.execute)
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    reader, writer = claim_stdio()
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(message)s")
    log.info("FGO tools ready, %s", "dry run" if toolbox.dry_run else "taps are on")
    try:
        McpServer(toolbox).serve(reader, writer)
    except (KeyboardInterrupt, BrokenPipeError):
        pass  # the client is gone
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
