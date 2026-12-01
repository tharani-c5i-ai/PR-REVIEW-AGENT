"""Test isolation, applied to EVERY test automatically:
  * no real network: any socket connection to a non-loopback host raises (httpx.MockTransport and fakes still work)
  * the developer's real .env is never read: tests run from an empty temp directory (main() loads ./.env)
  * no real keys or settings: ANTHROPIC_/OPENROUTER_/LANGSMITH_/GITHUB_/REVIEW_ variables are removed
  * LangSmith tracing is off, so no run is ever uploaded
"""
import os
import socket

import pytest

_REAL_CONNECT = socket.socket.connect
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _guarded_connect(self, address):
    host = address[0] if isinstance(address, tuple) else address
    if host not in _LOOPBACK:
        raise RuntimeError(f"network access is disabled in tests (tried to connect to {host!r})")
    return _REAL_CONNECT(self, address)


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.startswith(("ANTHROPIC_", "OPENROUTER_", "LANGSMITH_", "LANGCHAIN_", "GITHUB_", "REVIEW_")):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
