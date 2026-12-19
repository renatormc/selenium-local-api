"""The HTTP side of the API, without a browser."""

import http.client
import json
from collections.abc import Iterator
from typing import Any

import pytest

from selenium_local_api.activity_log import ActivityLog
from selenium_local_api.api_server import Api, ApiServer
from selenium_local_api.browser import Browser, OpenBrowserRequest, merge
from selenium_local_api.config import BrowserMode, Config, Settings
from selenium_local_api.errors import ApiError
from selenium_local_api.passwords import Passwords
from selenium_local_api.vault import Vault, VaultError


def no_vault() -> Vault:
    raise VaultError("none in the tests")


class Client:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        log = ActivityLog()
        api = Api(settings, Browser(settings, log), Passwords(no_vault), log)
        self.server = ApiServer(("127.0.0.1", 0), api)
        self.server.start()
        # a single connection: every answer must leave it ready for the next request
        self.connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)

    def call(
        self, method: str, path: str, body: bytes | None = None, **headers: str
    ) -> tuple[int, Any, http.client.HTTPMessage]:
        names = {name.replace("_", "-"): value for name, value in headers.items()}
        self.connection.request(method, path, body, names)
        response = self.connection.getresponse()
        data = response.read()
        is_json = response.headers.get("Content-Type") == "application/json"
        return response.status, json.loads(data) if is_json else data, response.headers


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Client]:
    # bot mode: nothing looks for a Chrome on a port
    path = tmp_path_factory.mktemp("settings") / "settings.toml"
    client = Client(Settings(path, Config(browser_mode=BrowserMode.BOT)))
    yield client
    client.connection.close()
    client.server.shutdown()
    client.server.server_close()


def test_status_and_docs(client: Client) -> None:
    assert client.call("GET", "/status")[1]["value"]["browser_open"] is False
    assert client.call("GET", "/browser")[1]["value"] == {"open": False, "opening": False, "browser": None}
    assert client.call("DELETE", "/browser")[1]["value"] == {"closed": False}
    status, _, headers = client.call("GET", "/")
    assert (status, headers["Location"]) == (307, "/swagger-ui/")
    assert b"swagger-ui-bundle.js" in client.call("GET", "/swagger-ui/")[1]
    assert b"/openapi.json" in client.call("GET", "/swagger-ui/swagger-initializer.js")[1]
    assert client.call("GET", "/swagger-ui/swagger-ui.css")[0] == 200
    assert client.call("GET", "/openapi.json")[1]["openapi"].startswith("3.1")


@pytest.mark.parametrize(
    ("method", "path", "body", "status", "type_"),
    [
        ("GET", "/title", None, 409, "browser_not_open"),
        ("POST", "/get", b'{"url": "x"}', 409, "browser_not_open"),
        ("GET", "/nope", None, 400, "invalid_argument"),
        ("GET", "/a/b", None, 404, "not_found"),
        ("GET", "/element/x", None, 404, "not_found"),
        ("GET", "/element/x/text/y", None, 404, "not_found"),
        ("GET", "/element/x/attribute/href", None, 409, "browser_not_open"),
        ("GET", "/swagger-ui/..%2Ficon.png", None, 404, "not_found"),
        ("PUT", "/browser", b"{}", 405, "method_not_allowed"),
        ("GET", "/batch", None, 405, "method_not_allowed"),
        ("POST", "/batch", b"[]", 400, "invalid_argument"),
        ("POST", "/command", None, 400, "invalid_argument"),
        ("POST", "/command", b"{", 400, "invalid_argument"),
        ("POST", "/command", b'{"a": NaN}', 400, "invalid_argument"),
        ("POST", "/command", b"\xff", 400, "invalid_argument"),
        ("POST", "/browser", b'{"args": "x"}', 400, "invalid_argument"),
        ("POST", "/get", b'{"url": "${var:a.user}"}', 500, "vault_error"),
    ],
)
def test_errors(client: Client, method: str, path: str, body: bytes | None, status: int, type_: str) -> None:
    received, answer, _ = client.call(method, path, body)
    assert (received, answer["ok"], answer["error"]["type"]) == (status, False, type_)


def test_chunked_body(client: Client) -> None:
    for _ in range(2):
        client.connection.request("POST", "/get", iter([b'{"url"', b': "x"}']), encode_chunked=True)
        response = client.connection.getresponse()
        assert (response.status, json.load(response)["error"]["type"]) == (409, "browser_not_open")


def test_origins(client: Client) -> None:
    status, _, headers = client.call("OPTIONS", "/get", Origin="http://localhost:3000")
    assert (status, headers["Access-Control-Allow-Origin"]) == (200, "http://localhost:3000")
    status, answer, headers = client.call("POST", "/get", b"{}", Origin="https://evil.com")
    assert (status, answer["error"]["type"]) == (403, "origin_not_allowed")
    assert "Access-Control-Allow-Origin" not in headers


def test_token(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client.settings, "config", Config(token="sé"))
    sent = "sé".encode().decode("latin-1")
    assert client.call("GET", "/status")[0] == 401
    assert client.call("GET", "/status", X_Api_Key="other")[0] == 401
    assert client.call("GET", "/status", X_Api_Key=sent)[0] == 200
    assert client.call("GET", "/status", Authorization=f"Bearer {sent}")[0] == 200
    assert client.call("GET", "/openapi.json")[0] == 200


def test_open_browser_options() -> None:
    request = OpenBrowserRequest.from_json({"headless": True, "start_url": " ", "binary": None, "other": 1})
    assert request == OpenBrowserRequest(headless=True)
    wrong: list[dict[str, Any]] = [
        {"headless": "yes"},
        {"args": [1]},
        {"implicit_wait_ms": -1},
        {"prefs": []},
    ]
    for options in wrong:
        with pytest.raises(ApiError):
            OpenBrowserRequest.from_json(options)


def test_merge() -> None:
    base: dict[str, Any] = {"a": {"args": ["1"], "b": 1}, "c": 1}
    merge(base, {"a": {"args": ["2"], "b": 2}, "d": {}})
    assert base == {"a": {"args": ["1", "2"], "b": 2}, "c": 1, "d": {}}
