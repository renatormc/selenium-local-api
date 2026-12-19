from pathlib import Path

import pytest

from selenium_local_api.config import BrowserMode, Config
from selenium_local_api.errors import InvalidConfigError


def load(folder: Path, text: str) -> Config:
    file = folder / "settings.toml"
    file.write_text(text, encoding="utf-8")
    return Config.load(file)


def test_missing_file_is_created_with_the_defaults(tmp_path: Path) -> None:
    file = tmp_path / "new.toml"
    assert Config.load(file) == Config()
    assert 'browser_mode = "port"' in file.read_text(encoding="utf-8")
    assert Config.load(file) == Config()


def test_saved_settings_are_read_back(tmp_path: Path) -> None:
    file = tmp_path / "settings.toml"
    config = Config(
        "[::1]:5000",
        'a"b\\c é😀\x7f1',
        ("https://a.com", "https://b.com"),
        "http://localhost:9515",
        BrowserMode.BOT,
        9300,
    )
    config.save(file)
    assert Config.load(file) == config
    assert config.address() == ("::1", 5000)


def test_absent_keys_keep_their_defaults(tmp_path: Path) -> None:
    config = load(tmp_path, "\ufefftoken = ' secret '\n")
    assert config.token == "secret"
    assert config.bind == Config().bind


@pytest.mark.parametrize(
    "text",
    [
        "tokn = 'x'",
        "token = ",
        "token = 1",
        "browser_mode = 'other'",
        "bind = 'localhost:80'",
        "bind = '127.0.0.1'",
        "bind = '::1:80'",
        "bind = '127.0.0.1:99999'",
        "chrome_port = 0",
        "chrome_port = true",
        "chrome_port = 4555",
        "webdriver_url = 'localhost'",
        "allowed_origins = 'https://a.com'",
    ],
)
def test_mistakes_are_reported_instead_of_ignored(tmp_path: Path, text: str) -> None:
    with pytest.raises(InvalidConfigError):
        load(tmp_path, text)


def test_only_local_pages_are_allowed_by_default() -> None:
    config = Config()
    for origin in ("http://localhost:3000", "http://[::1]:8080", "https://127.0.0.1"):
        assert config.origin_allowed(origin)
    for origin in (
        "https://evil.com",
        "http://localhost.evil.com",
        "null",
        "file://localhost",
        "%",
        "http://[",
    ):
        assert not config.origin_allowed(origin)


def test_configured_origins_replace_the_default() -> None:
    config = Config(allowed_origins=("https://a.com",))
    assert config.origin_allowed("https://a.com")
    assert not config.origin_allowed("http://localhost")
    assert Config(allowed_origins=("*",)).origin_allowed("https://b.com")
