# AGENTS.md

Guidance for coding agents working on **Selenium Local API** (`selenium-local-api`). User-facing docs
are in `README.md`; this file covers how the code is organized, how to verify changes, and the
traps that are easy to fall into.

## What this is

A Python (3.11+) desktop app, managed with uv and published on PyPI, that:
- drives **Google Chrome only** through WebDriver (Selenium; Selenium Manager downloads chromedriver).
  Two modes (`browser_mode` setting): in `port` mode (default) the app starts Chrome as an **independent
  process** with `--remote-debugging-port` and chromedriver only attaches to it (`debuggerAddress`), so
  Chrome outlives the app; in `bot` mode chromedriver launches Chrome and it is closed with the app,
- exposes a JSON HTTP API on `127.0.0.1:4555` (the standard library's `http.server`) with commands that mirror Selenium (Python),
- shows a small PySide6 window with an **Open browser / Close browser** button, *File → Preferences* and an activity log,
- serves Swagger UI at `/swagger-ui/` and the OpenAPI 3.1 spec at `/openapi.json`.

There is **exactly one browser at a time**. No session ids anywhere in the API, by design: do not
reintroduce multi-session support unless asked.

## Layout

The package is in `src/selenium_local_api/`.

| File | Role |
|---|---|
| `main.py` | Arguments, startup, signals, browser watcher thread, then the window (`--no-gui` skips it). |
| `config.py` | `Config`: the TOML file `~/.selenium-local-api.toml` (load, validate, save, origin check). `Settings`: the config in use. |
| `browser.py` | The single browser: `open` (launch or reconnect), `close` (quit Chrome), `shutdown` (app exit), `use` (exclusive access for commands), `prune_dead`. |
| `chrome.py`, `devtools.py` | Finding and starting Chrome, profiles and `Preferences`; the client for Chrome's debugging port. |
| `commands.py` | **Every command: name, tag, summary, parameters, return type and behavior**, in one registry. |
| `actions.py`, `params.py`, `key_names.py` | Steps of `actions` (ActionChains); parameter checks, schemas and enums; key names. |
| `session.py` | The WebDriver connection, conversion of elements to and from `{"element_id": ...}`, and parameter access (`Args`). |
| `passwords.py` | Saved logins, and their `${var:name.user}` / `${var:name.password}` placeholders in request bodies. |
| `vault/` | The system's password vault: Credential Manager through `ctypes`, the Secret Service through `secretstorage`, the `security` tool on macOS (untested). |
| `api_server.py` | Routes, origin and token checks, Swagger UI (`Api`), and the HTTP server (`ApiServer`). |
| `openapi.py` | The spec: `resources/openapi-base.json` (fixed routes, shared schemas) plus routes generated from `commands.py`. |
| `errors.py` | `ApiError` (status, `type`, message) and the mapping from Selenium's exceptions. |
| `gui/` | The window and its dialogs. Only this package may import PySide6, so `--no-gui` works without Qt's system libraries. |
| `resources/` | Icon, OpenAPI base and the vendored Swagger UI (unchanged files from the `swagger-ui-dist` npm package). |

| Other files | Role |
|---|---|
| `pyproject.toml`, `uv.lock` | Metadata, dependencies and tool settings. `project.version` is the only place with the version. |
| `.github/workflows/test.yml` | Lint, types and unit tests on Linux, Windows and macOS. |
| `.github/workflows/release.yml` | On a `v*` tag: tests, builds, publishes to PyPI and creates a GitHub release. PyPI knows its file name and the `pypi` environment: don't rename them. |
| `assets/icon.svg` | The app icon (source of `resources/icon.png`). |

## Build and run

```bash
uv run ruff format && uv run ruff check && uv run mypy && uv run pytest
uv run selenium-local-api --no-gui --config <scratch>/test.toml
uv build                  # wheel and sdist in dist/
```

mypy runs in strict mode for the current system; also check `uv run mypy --platform linux` (and `win32`,
`darwin`) after changing code that depends on the system.

## Verifying changes

The unit tests cover settings, parameters, passwords, the spec and the HTTP side, all without a browser. Verify browser behavior against a real Chrome:

1. Start the app with `--no-gui --config <file in a scratch directory>` and drive it with `curl`. **Never
   test with the user's real settings file** (`~/.selenium-local-api.toml`): without `--config` the app
   reads it, and creates it if missing.
2. Use a non-default `bind` port and `chrome_port` (e.g. `9241`) in the test settings, so you never attach
   to the user's real bot Chrome on 9230.
3. **Always open the browser with `"headless": true`** and either `"temporary_profile": true` or a
   `profile_dir` inside a scratch directory. **Never test with the default profile**: it belongs to the
   user, and because tabs are restored, test tabs would reappear in their real browser.
   **Never touch the user's saved passwords** either: set the `SELENIUM_LOCAL_API_VAULT=<test name>`
   environment variable and delete what you save.
4. Use `data:text/html,...` URLs for pages you need, so tests don't depend on the network.
5. Stop only the process **you started**, with `SIGTERM`/Ctrl+C or by closing the window (killing it skips
   the shutdown hook). In port mode a **non-headless Chrome keeps running after the app exits** (by
   design): finish with `DELETE /browser`, then make sure no test Chrome, chromedriver or app is left.
   To test that behavior without a window on the user's screen, pass
   `"args": ["--ozone-platform=headless"]` (Linux) or `["--window-position=-32000,-32000"]` (Windows).
6. After changing commands or routes, validate `--print-openapi` with `openapi-spec-validator` in a
   throw-away venv.

Don't take full-screen screenshots to check the window: they capture the user's other windows. Render the
app's own widgets instead (`widget.grab()`, with the `WA_DontShowOnScreen` attribute set before `show()`).

### Packaging

- Before a release, test the wheel installed on its own, not only `uv run`: use pipx with `PIPX_HOME`,
  `PIPX_BIN_DIR` and `PIPX_MAN_DIR` in a scratch folder. Never install into the user's real environment.
- There are two commands for the same `main`: `selenium-local-api`, and `selenium-local-api-gui`, which on
  Windows has no console (there `sys.stdout` and `sys.stderr` are `None`).
- On Windows each command is a small launcher that runs Python as a child process: to stop it, signal the
  process group, don't kill the launcher.

## Conventions

- **Language: English** everywhere: UI text, API messages, log lines, Swagger text, code comments
  and docs.
- **Response envelope**: `{"ok": true, "value": ...}` or `{"ok": false, "error": {"type", "message"}}`.
  Errors go through `ApiError`; `type` is a stable snake_case code (`browser_not_open`,
  `no_such_element`, `timeout`, ...). Keep chromedriver stack traces out of messages.
- **Command naming** follows Selenium's Python API in snake_case (`find_element`, `send_keys`,
  `switch_to_frame`). Elements cross the API as `{"element_id": "..."}`, WebDriver's own element id.
- **Type hints** everywhere; mypy strict must pass.
- An empty request body is allowed, and the Content-Type header is ignored.

### Adding a command

1. Register it in `commands.py` with `_get`, `_post` or `_act` (returns nothing): summary in the form "What it
   does — selenium_equivalent", behavior, parameters. Use `_get` only if it takes no body parameters. A
   required `element` parameter automatically places the route under `/element/{element_id}/...`.
2. Update the command table in `README.md`.

## Gotchas

- **Settings**: read `settings.config` when needed instead of caching values, so preferences apply
  without a restart (only `bind` needs one). An open browser keeps the mode and port in its `BrowserInfo`,
  so closing and watching must use those, not the current settings. A broken settings file must never fall
  back to defaults with the API running: that would drop the token.
- **Passwords**: never write one to a log, an error message or a file. `Passwords.redact` cleans the
  activity log and the errors sent by the API; new output that may quote a request must go through it. No
  route returns saved passwords, by design.
- **Locking**: the lock in `Browser` also serializes commands, and `/batch` holds it for the whole batch.
  Anything that must not wait behind a running command (the window, `/status`, `GET /browser`) reads the
  `info` property instead; `prune_dead` only tries the lock.
- **The remote `WebDriver`, not `webdriver.Chrome`**, is used on purpose: capabilities stay plain JSON, and
  local and external chromedrivers share one code path. The app starts and stops the chromedriver `Service`
  itself, apart from the console, so that Ctrl+C reaches only the app.
- **File detector**: Selenium's default one uploads a file when the text typed is the path of an existing
  file, hence `UselessFileDetector`.
- **Port mode**: chromedriver doesn't launch Chrome, so `goog:chromeOptions` `args`/`prefs` don't apply.
  Flags go on the command line in `launch`, and prefs are written into `<profile>/Default/Preferences`.
  `driver.quit()` only ends the chromedriver session; closing Chrome needs CDP `Browser.close`
  (`devtools.close_browser`). If Chrome exits immediately, it handed off to another Chrome already using the
  profile (`profile_in_use`).
- **Bot mode** must not touch `chrome_port`: a Chrome left open by port mode may be there. `excludeSwitches`
  removes chromedriver's `--password-store=basic`/`--use-mock-keychain`, which would make the logins saved
  by port mode in the shared profile unreadable on Linux and macOS.
- **No "unsupported command-line flag" warnings** in port mode: Chrome shows a warning bar for flags such as
  `--disable-blink-features=AutomationControlled`, `--ignore-certificate-errors`, `--no-sandbox` or
  `--disable-web-security`. Prefer a WebDriver capability or a pref (e.g. `acceptInsecureCerts`). Without
  `--enable-automation`, `navigator.webdriver` is already `false`.
- **Profile and session**: Chrome 136+ refuses automation through the user's *default* Chrome
  profile, and two Chrome instances can't share a `--user-data-dir`. That's why the app uses its own
  persistent profile. Session restore is `--restore-last-session` + the `session.restore_on_startup = 1`
  pref; the `profile.exit_type`/`exited_cleanly` prefs suppress the "didn't shut down correctly" bubble.
- **Port 9222 is avoided** on purpose: the user's `botsites` project uses it, and sharing a port means
  sharing a Chrome.
- **Shadow roots**: Selenium hides their id, so `Session` gives them ids of its own (`shadow-1`). They can
  only be searched or passed to scripts.
- **`POST /close` closes the current tab** (Selenium's `driver.close()`); `DELETE /browser` quits
  the browser. Don't "fix" this.
- **Origins**: with no `allowed_origins`, only `localhost`/`127.0.0.1` pages may call the API. This is a
  security boundary (it stops arbitrary websites from driving the browser), so don't widen the default. It
  must refuse the request, not just omit the CORS headers: since Content-Type is ignored, a page can send
  commands without a preflight. `/`, `/openapi.json` and `/swagger-ui*` are exempt from the token.
- Fixed routes (`/status`, `/browser`, `/batch`, ...) take priority over `/{cmd}`: a command with one of
  those names would be unreachable (a unit test checks it).
- **Qt threads**: widgets may only be touched from the window's thread. Slow work goes through
  `in_background` (`gui/widgets.py`); the state of the browser is polled by a timer, which also lets Python
  run its signal handlers.
