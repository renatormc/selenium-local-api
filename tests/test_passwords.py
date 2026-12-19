import json

import pytest

from selenium_local_api.errors import ApiError
from selenium_local_api.passwords import Login, Passwords


class MemoryVault:
    def __init__(self) -> None:
        self.entries: dict[str, str] = {}

    def names(self) -> list[str]:
        return list(self.entries)

    def get(self, name: str) -> str | None:
        return self.entries.get(name)

    def put(self, name: str, secret: str) -> None:
        self.entries[name] = secret

    def delete(self, name: str) -> None:
        self.entries.pop(name, None)


@pytest.fixture
def passwords() -> Passwords:
    vault = MemoryVault()
    saved = Passwords(lambda: vault)
    saved.save(None, "minhasenha", "renato", "12345")
    return saved


def test_placeholders_are_replaced_in_every_text(passwords: Passwords) -> None:
    body = {
        "a": "${var:minhasenha.user}",
        "b": ["x ${var:MinhaSenha.password} ${var:minhasenha.user}", 1, {"c": "${var:minhasenha.password}"}],
        "d": "${other} $1",
    }
    expected = {"a": "renato", "b": ["x 12345 renato", 1, {"c": "12345"}], "d": "${other} $1"}
    assert passwords.resolve(body) == expected


def test_values_are_used_as_they_are(passwords: Passwords) -> None:
    """Neither regex replacement characters nor placeholders inside a password mean anything."""
    passwords.save(None, "my.site 2", "ção", r'\1\g<0>"${var:minhasenha.user}')
    resolved = passwords.resolve("${var:my.site 2.user} ${var:my.site 2.password}")
    assert resolved == r'ção \1\g<0>"${var:minhasenha.user}'


def test_mistakes_are_errors(passwords: Passwords) -> None:
    with pytest.raises(ApiError) as error:
        passwords.resolve("${var:nope.user}")
    assert error.value.type == "unknown_password"
    for reference in ("minhasenha", "minhasenha.pass", ".user", ""):
        with pytest.raises(ApiError) as error:
            passwords.resolve(f"${{var:{reference}}}")
        assert error.value.type == "invalid_argument"


def test_editing(passwords: Passwords) -> None:
    passwords.save("minhasenha", "minhasenha", "maria", None)
    assert passwords.find("minhasenha") == Login("maria", "12345")
    passwords.save("minhasenha", "MinhaSenha", "maria", "x")
    assert passwords.names() == ["MinhaSenha"]
    passwords.save("MinhaSenha", "outra", "maria", None)
    assert passwords.names() == ["outra"]
    assert passwords.find("outra") == Login("maria", "x")


def test_invalid_entries_are_refused(passwords: Passwords) -> None:
    with pytest.raises(ApiError):
        passwords.save(None, "MINHASENHA", "a", "b")
    with pytest.raises(ApiError):
        passwords.save(None, "new", "a", None)
    for name in ("", "a}b", "a/b", "a*", ".a"):
        with pytest.raises(ApiError):
            passwords.save(None, name, "a", "b")
    assert passwords.names() == ["minhasenha"]


def test_used_passwords_are_redacted(passwords: Passwords) -> None:
    passwords.resolve("${var:minhasenha.password}")
    assert passwords.redact("typed 12345") == "typed ${var:minhasenha.password}"
    assert "12345" not in repr(passwords.find("minhasenha"))

    secret = '12345"6é'
    passwords.save(None, "longer", "u", secret)
    passwords.resolve("${var:longer.password}")
    for written in (secret, json.dumps(secret), json.dumps(secret, ensure_ascii=False)):
        assert passwords.redact(written).strip('"') == "${var:longer.password}"
