"""Minimal client for Chrome's remote-debugging port on this machine."""

import json
import time
import urllib.request
from http.client import HTTPException
from typing import Any

import websocket

_TIMEOUT = 2
# never through a proxy
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def version(port: int) -> dict[str, Any] | None:
    """``GET /json/version`` (None if no Chrome answers on the port)."""
    try:
        with _OPENER.open(f"http://127.0.0.1:{port}/json/version", timeout=_TIMEOUT) as response:
            info = json.load(response)
    except (OSError, HTTPException, ValueError):
        return None
    return info if isinstance(info, dict) and "Browser" in info else None


def is_running(port: int) -> bool:
    return version(port) is not None


def close_browser(port: int) -> bool:
    """Quits the Chrome on the port like the user would (so the open tabs are saved for next time).

    Waits until it is gone. Returns false if there was none, or if it is still there.
    """
    info = version(port)
    if info is None:
        return False
    try:
        # Chrome refuses connections with an Origin header
        socket = websocket.create_connection(
            info.get("webSocketDebuggerUrl", ""),
            timeout=5,
            suppress_origin=True,
            http_no_proxy=["127.0.0.1"],
        )
        try:
            socket.send('{"id":1,"method":"Browser.close"}')
            deadline = time.monotonic() + 5
            while is_running(port) and time.monotonic() < deadline:
                time.sleep(0.05)
        finally:
            socket.shutdown()  # type: ignore[no-untyped-call]
    except (OSError, ValueError, websocket.WebSocketException):
        pass  # checked below
    return not is_running(port)
