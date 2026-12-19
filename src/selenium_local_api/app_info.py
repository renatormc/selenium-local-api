"""Name, version and packaged files of the app."""

from importlib.metadata import version
from importlib.resources import files
from importlib.resources.abc import Traversable

NAME = "selenium-local-api"
TITLE = "Selenium Local API"
VERSION = version(NAME)

RESOURCES: Traversable = files("selenium_local_api") / "resources"
