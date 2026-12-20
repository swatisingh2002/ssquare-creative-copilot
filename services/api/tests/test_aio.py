"""Event loop selection: SelectorEventLoop on Windows only, uvicorn's own loop elsewhere."""

from __future__ import annotations

import asyncio
import sys

import pytest
from copilot_api import aio, cli


@pytest.mark.parametrize(("platform", "expected"), [("win32", asyncio.SelectorEventLoop), ("linux", None),
                                                    ("darwin", None)])
def test_loop_factory_by_platform(monkeypatch, platform, expected):
    monkeypatch.setattr(sys, "platform", platform)
    assert aio.loop_factory() is expected


def test_run_returns_the_coroutine_result():
    async def answer() -> int:
        return 42

    assert aio.run(answer()) == 42


class _FakeServer:
    calls: list[str] = []

    def __init__(self, config):
        self.config = config

    def run(self):
        _FakeServer.calls.append("run")

    async def serve(self):
        _FakeServer.calls.append(f"serve:{type(asyncio.get_running_loop()).__name__}")


@pytest.mark.parametrize(("platform", "expected"), [("linux", "run"), ("win32", f"serve:{asyncio.SelectorEventLoop.__name__}")])
def test_serve_uses_uvicorn_loop_except_on_windows(monkeypatch, platform, expected):
    import uvicorn

    _FakeServer.calls = []
    monkeypatch.setattr(uvicorn, "Server", _FakeServer)
    monkeypatch.setattr(uvicorn, "Config", lambda app, **kw: kw)
    monkeypatch.setattr("copilot_api.main.create_app", lambda: object())
    monkeypatch.setattr(sys, "argv", ["copilot-api", "serve", "--port", "8123"])
    monkeypatch.setattr(sys, "platform", platform)
    cli.main()
    assert _FakeServer.calls == [expected]
