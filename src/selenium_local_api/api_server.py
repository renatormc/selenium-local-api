"""The HTTP API, Swagger UI and the OpenAPI document."""

import base64
import hmac
import json
import re
import socket
import sys
import threading
from dataclasses import dataclass, field
from email.message import Message
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer, ThreadingMixIn
from typing import Any, NoReturn
from urllib.parse import unquote

from . import commands, openapi
from .activity_log import ActivityLog
from .app_info import NAME, RESOURCES, VERSION
from .browser import Browser, OpenBrowserRequest
from .config import Settings
from .errors import ApiError, bad_request, to_api_error
from .passwords import Passwords
from .session import Session

_SWAGGER_INITIALIZER = b"""\
window.onload = () => {
  window.ui = SwaggerUIBundle({
    url: "/openapi.json",
    dom_id: "#swagger-ui",
    deepLinking: true,
    presets: [SwaggerUIBundle.presets.apis, SwaggerUIStandalonePreset],
    plugins: [SwaggerUIBundle.plugins.DownloadUrl],
    layout: "StandaloneLayout"
  });
};
"""
_CONTENT_TYPES = {
    "html": "text/html; charset=utf-8",
    "css": "text/css",
    "js": "text/javascript",
    "png": "image/png",
}


@dataclass
class Request:
    method: str
    path: str
    headers: Message
    body: bytes


@dataclass
class Response:
    status: int
    content_type: str | None = None
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)

    @staticmethod
    def json(status: int, value: Any) -> "Response":
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return Response(status, "application/json", text.encode("utf-8", "replace"))

    @staticmethod
    def ok(value: Any) -> "Response":
        return Response.json(200, {"ok": True, "value": value})


class Api:
    """Answers the requests; independent of the HTTP server."""

    def __init__(self, settings: Settings, browser: Browser, passwords: Passwords, log: ActivityLog) -> None:
        self._settings = settings
        self._browser = browser
        self._passwords = passwords
        self._log = log
        self._openapi = json.dumps(openapi.document(), ensure_ascii=False).encode()

    def respond(self, request: Request) -> Response:
        cors: dict[str, str] = {}
        try:
            self._check_origin(request.headers, cors)
            response = self._respond(request)
        except Exception as e:
            error = to_api_error(e)
            response = Response.json(error.status, {"ok": False, "error": self._error_json(error)})
        response.headers.update(cors)
        return response

    def _respond(self, request: Request) -> Response:
        path = request.path
        if request.method == "OPTIONS":
            return Response(200)
        # the docs open without a token (Swagger has an "Authorize" button for the calls)
        if path in ("/", "/swagger-ui"):
            return Response(307, headers={"Location": "/swagger-ui/"})
        if path == "/openapi.json":
            return Response(200, "application/json", self._openapi)
        if path.startswith("/swagger-ui/"):
            return _swagger_ui(path.removeprefix("/swagger-ui/"))
        self._check_token(request.headers)
        return self._route(request)

    def _check_origin(self, received: Message, cors: dict[str, str]) -> None:
        """Answers CORS and refuses calls from pages of other origins.

        Hiding the response (all that CORS does) is not enough: bodies are accepted with any Content-Type,
        so a page could send commands without a preflight request and not care about the answer.
        """
        origin = received.get("Origin")
        if origin is None:
            return
        cors["Vary"] = "Origin"
        if self._settings.config.origin_allowed(origin):
            cors["Access-Control-Allow-Origin"] = origin
            cors["Access-Control-Allow-Methods"] = "GET,POST,DELETE,OPTIONS"
            cors["Access-Control-Allow-Headers"] = "content-type,authorization,x-api-key"
        # Swagger UI opened through the listen address (when it isn't localhost)
        elif origin != f"http://{received.get('Host')}":
            raise ApiError(
                403,
                "origin_not_allowed",
                f"pages from {origin} may not use this API; add it to the allowed origins in the preferences",
            )

    def _check_token(self, headers: Message) -> None:
        token = self._settings.config.token
        if not token:
            return
        bearer, key = headers.get("Authorization"), headers.get("X-Api-Key")
        if not _matches(f"Bearer {token}", bearer) and not _matches(token, key):
            raise ApiError(401, "unauthorized", "missing or invalid token")

    # ---- API routes ----

    def _route(self, request: Request) -> Response:
        method = request.method
        match request.path:
            case "/status":
                _allow(method, "GET")
                return Response.ok(
                    {
                        "ready": True,
                        "version": VERSION,
                        "browser_open": self._browser.info is not None,
                        "browser_opening": self._browser.opening,
                    }
                )
            case "/browser":
                _allow(method, "GET", "POST", "DELETE")
                return self._browser_route(request)
            case "/command":
                _allow(method, "POST")
                return Response.ok(self._use_and_run(_required_object(self._body(request))))
            case "/batch":
                _allow(method, "POST")
                return self._batch(_required_object(self._body(request)))
            case "/screenshot.png":
                _allow(method, "GET")
                return Response(200, "image/png", base64.b64decode(self._use_and_run({"cmd": "screenshot"})))
        return self._command_route(request)

    def _command_route(self, request: Request) -> Response:
        """Generic routes: every command becomes ``/{cmd}`` or ``/element/{element_id}/{cmd}``."""
        element_id: str | None = None
        attribute: str | None = None
        match [unquote(part) for part in request.path.removeprefix("/").split("/")]:
            case ["element", element_id, name]:
                pass
            # /element/{element_id}/attribute/href
            case ["element", element_id, name, attribute] if name in openapi.NAMED:
                pass
            case [name] if name != "element":
                pass
            case _:
                _not_found()
        _allow(request.method, "GET", "POST")
        json_body = self._body(request)
        body = {} if json_body is None else _required_object(json_body)
        body["cmd"] = name
        if element_id is not None:
            # searches run inside the element; other commands run on it
            search = name in ("find_element", "find_elements", "wait")
            body["parent" if search else "element"] = element_id
        if attribute is not None:
            body["name"] = attribute
        commands.find(name)
        return Response.ok(self._use_and_run(body))

    def _browser_route(self, request: Request) -> Response:
        if request.method == "POST":
            body = self._body(request)
            options = OpenBrowserRequest.from_json({} if body is None else _required_object(body))
            return Response.ok(self._browser.open(options).to_json())
        if request.method == "DELETE":
            return Response.ok({"closed": self._browser.close()})
        info = self._browser.info
        return Response.ok(
            {
                "open": info is not None,
                "opening": self._browser.opening,
                "browser": info.to_json() if info else None,
            }
        )

    def _use_and_run(self, body: dict[str, Any]) -> Any:
        with self._browser.use() as session:
            return self._run(session, body)

    def _run(self, session: Session, body: dict[str, Any]) -> Any:
        """Runs the command in the ``cmd`` field and logs the outcome."""
        cmd = body.get("cmd")
        name = cmd if isinstance(cmd, str) else ""
        try:
            result = commands.run(session, name, body)
        except Exception as e:
            error = to_api_error(e)
            self._log.add(f"ERROR {name}: {error.type} - {error.message}")
            raise error from e
        self._log.add(f"OK    {name}")
        return result

    def _batch(self, request: dict[str, Any]) -> Response:
        """Runs several commands in sequence, with the browser reserved for the whole batch."""
        batch = request.get("commands")
        if not isinstance(batch, list):
            raise bad_request("batch: `commands` must be a list of commands")
        continue_on_error = request.get("continue_on_error") is True
        results: list[dict[str, Any]] = []
        with self._browser.use() as session:
            for index, command in enumerate(batch):
                try:
                    value = self._run(session, _required_object(command))
                    results.append({"index": index, "ok": True, "value": value})
                except ApiError as e:
                    results.append({"index": index, "ok": False, "error": self._error_json(e)})
                    if not continue_on_error:
                        break
        return Response.json(200, {"ok": all(result["ok"] for result in results), "value": results})

    def _error_json(self, error: ApiError) -> dict[str, str]:
        """Selenium's messages may quote what was sent, e.g. a selector."""
        return {"type": error.type, "message": self._passwords.redact(error.message)}

    def _body(self, request: Request) -> Any:
        """The JSON body whatever its Content-Type, or None if empty, with the saved passwords in place.

        Call it before taking the browser: the vault may ask the user to unlock it.
        """
        if not request.body.strip():
            return None
        try:
            value = json.loads(request.body.decode("utf-8"), parse_constant=_reject_constant)
        except (ValueError, RecursionError) as e:
            raise bad_request(f"invalid JSON body: {e}") from e
        return self._passwords.resolve(value)


def _reject_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not valid JSON")


def _matches(expected: str, received: str | None) -> bool:
    if received is None:
        return False
    # the bytes of a header are decoded as latin-1
    return hmac.compare_digest(expected.encode(), received.encode("latin-1", "replace"))


def _required_object(body: Any) -> dict[str, Any]:
    if isinstance(body, dict):
        return body
    raise bad_request("a JSON body is required" if body is None else "the body must be a JSON object")


def _allow(method: str, *allowed: str) -> None:
    if method not in allowed:
        raise ApiError(405, "method_not_allowed", "use " + " or ".join(allowed))


def _not_found() -> NoReturn:
    raise ApiError(404, "not_found", "no such route; see /swagger-ui/")


def _swagger_ui(file: str) -> Response:
    name = file or "index.html"
    if name == "swagger-initializer.js":
        return Response(200, "text/javascript", _SWAGGER_INITIALIZER)
    resource = RESOURCES / "swagger-ui" / name
    if not re.fullmatch(r"[\w-]+(\.[\w-]+)+", name) or not resource.is_file():
        _not_found()
    content_type = _CONTENT_TYPES.get(name.rpartition(".")[2], "application/octet-stream")
    return Response(200, content_type, resource.read_bytes())


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    server: "ApiServer"

    def version_string(self) -> str:
        return NAME

    def log_message(self, format: str, *args: Any) -> None:
        pass  # the activity log has the commands

    def _handle(self) -> None:
        try:
            body = self._read_body()
        except ValueError:
            self.close_connection = True
            error = {"type": "invalid_argument", "message": "malformed request body"}
            response = Response.json(400, {"ok": False, "error": error})
        else:
            path = self.path.partition("?")[0]
            response = self.server.api.respond(Request(self.command, path, self.headers, body))
        self.send_response(response.status)
        for name, value in response.headers.items():
            self.send_header(name, value)
        if response.content_type is not None:
            self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(response.body)

    # every method gets here, so that the wrong ones are answered in JSON too
    do_GET = do_POST = do_DELETE = do_OPTIONS = do_PUT = do_PATCH = do_HEAD = _handle

    def _read_body(self) -> bytes:
        """Always reads it all, so the connection can be reused even if the request is refused."""
        if "chunked" not in self.headers.get("Transfer-Encoding", "").lower():
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0:
                raise ValueError("negative length")
            return self.rfile.read(length)
        body = b""
        while size := int(self.rfile.readline(1000).partition(b";")[0], 16):
            if size < 0:
                raise ValueError("negative length")
            body += self.rfile.read(size)
            self.rfile.readline(1000)
        while self.rfile.readline(65536).strip():
            pass  # trailers
        return body


class ApiServer(ThreadingMixIn, TCPServer):
    daemon_threads = True
    request_queue_size = 64
    # on Windows, this option would let two programs listen on the same port
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, address: tuple[str, int], api: Api) -> None:
        self.api = api
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        super().__init__(address, _Handler)

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def start(self) -> None:
        threading.Thread(target=self.serve_forever, name="api-server", daemon=True).start()

    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exception(), ConnectionError):  # the client went away
            super().handle_error(request, client_address)
