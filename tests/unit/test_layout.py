import importlib

import pytest


@pytest.mark.parametrize("name", [
    "setuhaul.config", "setuhaul.clock", "setuhaul.db.migrate", "setuhaul.models",
    "setuhaul.capacity", "setuhaul.booking", "setuhaul.conversation", "setuhaul.llm",
    "setuhaul.scheduling", "setuhaul.api", "setuhaul.web",
])
def test_package_modules_import(name):
    assert importlib.import_module(name)


def test_pinned_libraries_installed():
    from importlib.metadata import version
    pins = {"fastapi": "0.115.12", "uvicorn": "0.34.2", "pydantic": "2.11.5",
            "httpx": "0.28.1", "pytest": "8.3.5", "pytest-cov": "6.1.1"}
    assert {name: version(name) for name in pins} == pins
