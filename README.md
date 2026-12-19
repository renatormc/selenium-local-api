# Selenium Local API

A browser bot written in Python (PySide6, Selenium): it controls **Google Chrome** through WebDriver (Selenium) and exposes
everything as a JSON HTTP API on `localhost`, with command names that mirror Selenium (Python).
A small window lets the user open and close the controlled browser. There is **a single browser** at
a time: no session ids, commands go straight to it.

Chrome behaves like a regular browser: it uses a **persistent profile** (logins, cookies, history and
extensions are kept between runs) and **reopens the tabs from last time**. You choose whether it **keeps
running after the app is closed** or is closed with it (see [Browser mode](#browser-mode)).

## Installing

You need **Google Chrome** and **Python 3.11 or newer**. Install the app from
[PyPI](https://pypi.org/project/selenium-local-api/) with [pipx](https://pipx.pypa.io/), which gives it an
environment of its own and adds its commands to your `PATH`:

```bash
pipx install selenium-local-api
selenium-local-api
```

| | Command |
|---|---|
| Update | `pipx upgrade selenium-local-api` |
| Uninstall (keeps the Chrome profile, the settings and the saved passwords) | `pipx uninstall selenium-local-api` |
| Install a specific version | `pipx install --force selenium-local-api==0.3.0` |
| Install the code from GitHub, not released yet | `pipx install git+https://github.com/renatormc/selenium-local-api` |

**If you don't have pipx:**

- Windows: `py -m pip install --user pipx`, then `py -m pipx ensurepath`
- Ubuntu/Debian: `sudo apt install pipx`, then `pipx ensurepath`
- macOS: `brew install pipx`, then `pipx ensurepath`

Open a new terminal afterwards, so that the new `PATH` applies. If you use [uv](https://docs.astral.sh/uv/),
`uv tool install selenium-local-api` does the same as pipx, and also downloads Python if needed.

**Opening it without a terminal (Windows).** `selenium-local-api-gui` is the same app without a console
window. For a shortcut, run this in PowerShell; it puts one in the Start menu:

```powershell
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Programs'))\Selenium Local API.lnk")
$shortcut.TargetPath = (Get-Command selenium-local-api-gui).Source
$shortcut.Save()
```

**Linux libraries.** The window uses Qt, which needs some system libraries. Desktops usually have them; if
the app reports a missing one, on Ubuntu/Debian install
`sudo apt install libegl1 libgl1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0`.
With `--no-gui` they aren't needed.

### Coming from version 0.2 or older

Those versions were installed by a setup program or `install.sh`. Close the app and uninstall it before
installing this one: on Windows in *Settings → Apps*; on Linux, delete `~/.local/lib/selenium-local-api`,
`~/.local/bin/selenium-local-api` and the menu entry (`selenium-local-api.desktop` in
`~/.local/share/applications`). The settings, the Chrome profile and the API stay the same.

### Command line

```bash
selenium-local-api                         # with the window
selenium-local-api --no-gui                # API only (server)
selenium-local-api --config my.toml        # another settings file
selenium-local-api --print-openapi > openapi.json   # export the spec
selenium-local-api --version
```

## Using the app

In the window:
- **File → Preferences** edits the [settings](#settings).
- **File → Passwords** saves users and passwords to [use in the requests](#saved-passwords).
- **Open browser** starts the controlled Chrome. Options: headless mode and a URL to open.
- **Close browser** closes Chrome. If the user closes the Chrome window, the app notices on its own.
- **Activity** shows every command received through the API.
- Closing the app (or Ctrl+C / SIGTERM) leaves Chrome open or closes it, depending on the browser mode.

### Browser mode

Chosen in *File → Preferences* (`browser_mode` in the settings file). A change applies the next time the
browser is opened.

**Connect to Chrome through a port** (`"port"`, the default). The program starts Chrome as an independent
process (its own session/process group), with `--remote-debugging-port`, and chromedriver only
**attaches** to it (`debuggerAddress`). Closing the app just disconnects: Chrome stays open, and the app
reconnects to it on the next start. "Open browser" also reconnects to a Chrome that is already running
on the port instead of starting a new one. (A headless Chrome is closed with the app, since nobody could
see or close it.) The port is `9230` by default (`chrome_port`). Like any Chrome debugging port, it lets
local processes control that Chrome; it only listens on `127.0.0.1`.

**Open Chrome as a bot** (`"bot"`). chromedriver starts Chrome, as Selenium normally does, and Chrome is
**closed when the app is closed**. If the app is killed instead of closed (e.g. from the Task Manager),
Chrome may be left open.

Your web app can also open/close the browser (`POST`/`DELETE /browser`); the window reflects it.

### Profile and session

- The profile lives in `~/.local/share/selenium-local-api/chrome-profile` (Linux;
  `%APPDATA%\selenium-local-api\chrome-profile` on Windows, `~/Library/Application Support/...` on macOS).
  Sign in to sites once in the controlled browser and they stay signed in.
- Open tabs are restored the next time Chrome starts (Chrome's "Continue where you left off"). A
  `start_url` replaces the current tab.
- The app writes its preferences (session restore, no
  "save password?" popup, no "didn't shut down correctly" bubble, plus any `prefs` you pass) into
  `<profile>/Default/Preferences` before starting Chrome.
- This is a profile of its own, separate from your everyday Chrome: Chrome (136+) refuses to be
  automated through its default profile, and two Chrome instances cannot share a profile folder.
  For the same reason, only one Chrome may use this profile at a time: if a Chrome the app is not
  connected to is using it, opening fails with `profile_in_use`. This includes a Chrome left open in
  port mode after switching to bot mode: close its window first.
- In port mode Chrome is started with no automation flags, so there is no "controlled by automated test software"
  bar, `navigator.webdriver` is `false`, and popup blocking, sync and default apps work as usual.
  In bot mode chromedriver adds its usual flags, so the bar is shown and `navigator.webdriver` is `true`.
- Through the API: `profile_dir` picks another folder, `temporary_profile: true` uses a throw-away
  profile (deleted when the browser is closed), `restore_session: false` starts without the previous tabs.
  These launch options only apply when Chrome is not already running.

chromedriver is **downloaded automatically** in the version that matches the installed Chrome
(by Selenium Manager, cached in `~/.cache/selenium`). To use an already running chromedriver/Selenium Grid, set
`webdriver_url` or pass `remote_url` when opening the browser.

### Settings

Settings are kept in `.selenium-local-api.toml` in your home folder (`~` on Linux/macOS,
`%USERPROFILE%` on Windows), created on the first start. Change them in *File → Preferences*, or edit the
file and restart the app:

| Key               | Default            | Description |
|-------------------|--------------------|-------------|
| `bind`            | `"127.0.0.1:4555"` | Listen address (a change needs a restart) |
| `token`           | `""` (none)        | Requires `Authorization: Bearer <token>` or `X-Api-Key: <token>` |
| `allowed_origins` | `[]` (localhost only) | CORS origins, e.g. `["https://app.example.com"]`, or `["*"]` |
| `webdriver_url`   | `""` (automatic)   | External chromedriver (e.g. `"http://localhost:9515"`) |
| `browser_mode`    | `"port"`           | `"port"` or `"bot"`, see [Browser mode](#browser-mode) |
| `chrome_port`     | `9230`             | Chrome remote-debugging port (port mode) |

If the file has an error (such as an unknown key), the API doesn't start and the app shows the problem.
The `BOT_*` environment variables of earlier versions are ignored.

Pages from origins that aren't allowed are refused (403), not just kept from reading the answer.

## Saved passwords

*File → Passwords* saves a user and a password under a name, so your scripts don't need to contain them.
They are kept in the vault of the operating system, not in a file of the app: Credential Manager on Windows,
the desktop's keyring on Linux (GNOME Keyring, KWallet) and the login keychain on macOS.

In any text of a JSON body, `${var:NAME.user}` and `${var:NAME.password}` are replaced by the saved values
before the command runs. For a login saved as `mysite`:

```bash
curl -s -X POST $A/element/$USER_FIELD/send_keys -d '{"text": "${var:mysite.user}"}'
curl -s -X POST $A/element/$PASSWORD_FIELD/send_keys -d '{"text": "${var:mysite.password}", "keys": ["ENTER"]}'
```

- It works in every command, in `/batch` and in `POST /browser`, also in the middle of a longer text.
  Names ignore upper and lower case.
- **Use single quotes** around it in shells (as above) and in JavaScript: inside double quotes (Bash,
  PowerShell) or backticks (JavaScript), `${...}` is replaced by the language itself before it is sent.
- In `execute_script`, pass it in `args` instead of writing it inside `script`, where a quote in the password
  would break the code.
- An unknown name answers **400** with `type: "unknown_password"`, and nothing runs.
- Passwords are left out of the activity log and of error messages. But whoever can call the API can use
  them, and could read one back (e.g. by typing it into a page and reading the field). Set a `token` in the
  preferences if other programs or users of the computer shouldn't.

## API docs (Swagger)

With the app running, open **http://127.0.0.1:4555/swagger-ui/** (or click "API docs (Swagger)" in
the window). Every route is listed with its parameters, examples and a **Try it out** button. The
OpenAPI 3.1 spec is served at `/openapi.json`; you can generate a typed client for your web app from it
(e.g. `openapi-typescript`, `orval`). The docs open even when a token is set; use **Authorize**
for the calls.

The docs are generated from the code: a command added to `commands.py` shows up in Swagger automatically.

## Response format

```json
{ "ok": true,  "value": ... }
{ "ok": false, "error": { "type": "no_such_element", "message": "..." } }
```

When no browser is open, commands answer **409** with `type: "browser_not_open"`.
Elements are referenced by `element_id` (WebDriver's own id): `{"element_id": "..."}`.
POST bodies are optional for commands without parameters (an empty body is fine).

## Routes

| Method | Route | Description |
|---|---|---|
| GET | `/status` | Service health and whether the browser is open |
| GET / POST / DELETE | `/browser` | Status / open (or reconnect to) Chrome / close Chrome |
| GET or POST | `/{cmd}` | Run a command (body = parameters), e.g. `POST /get`, `GET /title` |
| GET or POST | `/element/{eid}/{cmd}` | Element command (`element` is filled in), e.g. `POST /element/{eid}/click` |
| GET | `/element/{eid}/{attribute\|property\|css_value}/{name}` | Shortcut, e.g. `/element/{eid}/attribute/href` |
| POST | `/command` | One command: `{"cmd": "...", ...}` |
| POST | `/batch` | A list of commands run in sequence |
| GET | `/screenshot.png` | Screenshot as an image |

### Opening the browser — `POST /browser`

Usually the browser is opened with the button in the window, but the API can open it too. If the app
is already connected, nothing changes and its info is returned; in port mode, if Chrome is running but
not connected, the app reconnects to it (`reconnected: true`) and the launch options are ignored.
Every field is optional:

```json
{
  "headless": false,
  "start_url": "https://example.com",
  "args": ["--window-size=1280,800"],
  "profile_dir": null,               // default: the app's persistent profile
  "temporary_profile": false,        // true = throw-away profile
  "restore_session": true,           // reopen the tabs from last time
  "binary": null,                    // Chrome path (default: detected)
  "prefs": {},                       // goog:chromeOptions.prefs
  "capabilities": {},                // extra W3C capabilities (deep-merged)
  "remote_url": null,
  "accept_insecure_certs": false,
  "page_load_timeout_ms": 30000,
  "implicit_wait_ms": 0,
  "script_timeout_ms": 30000
}
```

Commands run one at a time: concurrent calls wait for the previous one to finish.
Note: `POST /close` closes only the current tab (`driver.close()`); to close the browser use `DELETE /browser`.

### Commands

`by` accepts `css` / `css selector`, `xpath`, `id`, `name`, `tag_name`, `class_name`, `link_text`, `partial_link_text`.

| Selenium (Python) | Command | Parameters |
|---|---|---|
| `driver.get(url)` | `get` | `url` |
| `driver.current_url` / `title` / `page_source` | `current_url` / `title` / `page_source` | — |
| `back()` / `forward()` / `refresh()` | `back` / `forward` / `refresh` | — |
| `find_element(By, v)` | `find_element` | `by`, `value`, `parent?` |
| `find_elements(By, v)` | `find_elements` | `by`, `value`, `parent?` |
| `WebDriverWait(...).until(EC...)` | `wait` | `by`, `value`, `condition` (`present`, `visible`, `clickable`, `invisible`, `not_present`), `timeout_ms` (10000), `poll_ms` (250), `parent?` |
| `switch_to.active_element` | `active_element` | — |
| `el.click()` / `el.clear()` | `click` / `clear` | `element` |
| `el.send_keys(...)` | `send_keys` | `element`, `text?`, `keys?` (e.g. `["ENTER"]`) |
| `el.text` / `tag_name` / `rect` | `text` / `tag_name` / `rect` | `element` |
| `el.get_attribute` / `get_property` / `value_of_css_property` | `attribute` / `property` / `css_value` | `element`, `name` |
| `is_displayed()` / `is_enabled()` / `is_selected()` | `is_displayed` / `is_enabled` / `is_selected` | `element` |
| `innerHTML` / `outerHTML` | `inner_html` / `outer_html` | `element` |
| — | `scroll_into_view` / `focus` | `element` |
| `el.shadow_root` | `shadow_root` | `element` |
| `el.screenshot_as_base64` | `element_screenshot` | `element` |
| `Select(el).select_by_*` | `select` | `element`, `value` \| `text` \| `index` |
| `execute_script` / `execute_async_script` | `execute_script` / `execute_async_script` | `script`, `args` (`{"element_id": ...}` becomes an element) |
| `window_handles` / `current_window_handle` | `window_handles` / `current_window_handle` | — |
| `switch_to.window(h)` | `switch_to_window` | `handle` |
| `switch_to.new_window('tab')` | `new_window` | `kind`: `tab` \| `window` |
| `close()` | `close` | — |
| `get/set_window_rect`, `maximize/minimize/fullscreen_window` | `get_window_rect`, `set_window_rect`, `maximize`, `minimize`, `fullscreen` | `x? y? width? height?` |
| `switch_to.frame(...)` | `switch_to_frame` | `index` \| `element` |
| `switch_to.parent_frame()` / `default_content()` | `switch_to_parent_frame` / `switch_to_default_content` | — |
| `switch_to.alert` (`text`, `accept`, `dismiss`, `send_keys`) | `alert_text`, `accept_alert`, `dismiss_alert`, `send_alert_text` | `text` |
| cookies | `get_cookies`, `get_cookie`, `add_cookie`, `delete_cookie`, `delete_all_cookies` | `name` / `cookie: {name, value, path?, domain?, secure?, httpOnly?, expiry?, sameSite?}` |
| `get_screenshot_as_base64()` | `screenshot` | — |
| `print_page()` | `print_page` | `params?` (returns a base64 PDF) |
| `implicitly_wait` / `set_page_load_timeout` / `set_script_timeout` | `set_timeouts`, `get_timeouts` | `implicit_ms?`, `page_load_ms?`, `script_ms?` |
| `ActionChains` | `actions` | `actions: [...]` (see below) |
| `time.sleep` | `sleep` | `ms` |

Actions (`type`): `move_to_element {element, x_offset?, y_offset?}`, `move_to {x,y}`, `move_by_offset {x,y}`,
`click`, `double_click`, `context_click`, `click_and_hold`, `release` (all with `element?`),
`key_down` / `key_up {key, element?}` (key name or a character), `send_keys {text?, keys?, element?}`,
`drag_and_drop {source, target}`, `drag_and_drop_by_offset {source, x, y}`.

Keys (`keys`): `ENTER`, `RETURN`, `TAB`, `ESCAPE`, `BACKSPACE`, `DELETE`, `SPACE`, `SHIFT`, `CONTROL`,
`ALT`, `META`, `UP/DOWN/LEFT/RIGHT` (or `ARROW_*`), `HOME`, `END`, `PAGE_UP`, `PAGE_DOWN`, `INSERT`,
`F1`–`F12`, `NUMPAD0`–`NUMPAD9`, etc.

## Examples

```bash
A=localhost:4555   # with the browser opened from the window

curl -s -X POST $A/get -H 'content-type: application/json' -d '{"url":"https://example.com"}'
curl -s $A/title
EID=$(curl -s -X POST $A/find_element -H 'content-type: application/json' \
  -d '{"by":"css","value":"h1"}' | jq -r .value.element_id)
curl -s $A/element/$EID/text
curl -s $A/element/$EID/attribute/class
```

Batch (the browser is reserved for the whole batch; stops at the first error unless `continue_on_error: true`):

```bash
curl -s -X POST $A/batch -H 'content-type: application/json' -d '{
  "commands": [
    {"cmd": "get", "url": "https://duckduckgo.com"},
    {"cmd": "wait", "by": "name", "value": "q", "condition": "clickable"},
    {"cmd": "execute_script", "script": "return document.title"}
  ]
}'
```

### JavaScript client (from your web app)

```js
const API = "http://127.0.0.1:4555";

async function call(path, body, method = body ? "POST" : "GET") {
  const r = await fetch(API + path, {
    method,
    headers: { "Content-Type": "application/json" /*, Authorization: "Bearer TOKEN" */ },
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json();
  if (!j.ok) throw Object.assign(new Error(j.error?.message ?? "error"), j.error ?? {});
  return j.value;
}

const browser = {
  status: () => call("/browser"),                        // { open, opening, browser }
  open: (opts = {}) => call("/browser", opts),
  close: () => call("/browser", undefined, "DELETE"),
  cmd: (name, params = {}) => call(`/${name}`, params),
  get: (url) => browser.cmd("get", { url }),
  find: (by, value) => browser.cmd("find_element", { by, value }).then(e => e.element_id),
  wait: (by, value, condition = "visible", timeout_ms = 10000) =>
    browser.cmd("wait", { by, value, condition, timeout_ms }).then(e => e.element_id),
  click: (el) => call(`/element/${el}/click`, {}),
  type: (el, text, keys) => call(`/element/${el}/send_keys`, { text, keys }),
  text: (el) => call(`/element/${el}/text`),
  js: (script, ...args) => browser.cmd("execute_script", { script, args }),
  batch: (commands, continue_on_error = false) => call("/batch", { commands, continue_on_error }),
};

// usage (the user already clicked "Open browser")
await browser.get("https://example.com");
const h1 = await browser.wait("css", "h1");
console.log(await browser.text(h1));
```

## Development

The project is managed with [uv](https://docs.astral.sh/uv/), which also installs Python and the libraries:

```bash
git clone https://github.com/renatormc/selenium-local-api.git
cd selenium-local-api
uv run selenium-local-api                  # runs the app from the source code
uv run pytest                              # unit tests
uv run mypy                                # type checks
uv run ruff check && uv run ruff format    # lint and formatting
uv build                                   # builds the package, in dist/
```

To install your copy of the code as an app, use `pipx install .` (add `--force` to replace an installed one).

### Releases

Pushing a version tag runs the tests, publishes the package to PyPI and creates a GitHub release
(`.github/workflows/release.yml`). The tag must match the version in `pyproject.toml`:

```bash
uv version 0.4.0                           # or: uv version --bump minor
git commit -am "Version 0.4.0"
git tag v0.4.0
git push origin main v0.4.0
```

PyPI never accepts the same version twice, even if it was deleted there: to fix a release, publish a new one.

**Setup, only once, before the first release.** The workflow publishes with PyPI's
[trusted publishing](https://docs.pypi.org/trusted-publishers/), so there is no token to store:

1. Sign in to PyPI and open [Publishing](https://pypi.org/manage/account/publishing/).
2. Under "Add a new pending publisher", choose GitHub and fill in:

   | Field | Value |
   |---|---|
   | PyPI Project Name | `selenium-local-api` |
   | Owner | `renatormc` |
   | Repository name | `selenium-local-api` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

3. Optional: in the repository on GitHub, *Settings → Environments → pypi* can require your approval before
   each release.
