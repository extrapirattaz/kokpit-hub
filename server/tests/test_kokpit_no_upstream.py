"""Kokpit Hub never contacts the Harness Maxxing servers: no counter, licence, feedback, catalogue or code move."""
from __future__ import annotations

import urllib.request

import pytest

from maxxing import community, feedback, license, register


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a request left this server")
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(license, "API", "https://api.harness-maxxing.com")
    monkeypatch.setattr(license, "GIT_URL", "https://github.com/makushingu/harness-maxxing.git")
    monkeypatch.delenv("MAXXING_LICENSE_PING", raising=False)


def test_the_upstream_hosts():
    assert license.upstream("https://api.harness-maxxing.com/v1/x") and license.upstream("https://harness-maxxing.com")
    assert license.upstream("https://github.com/makushingu/harness-maxxing.git")
    assert not license.upstream("https://github.com/extrapirattaz/kokpit-hub.git")
    assert not license.upstream("http://127.0.0.1:9999") and not license.upstream("https://evil-harness-maxxing.com")


def test_nothing_leaves(mx, no_network):
    assert register._offline() and not register.heartbeat_due()
    assert register._call("POST", "/v1/heartbeat", {})["error"] == "offline"
    register.save(count=True, email="someone@example.org")      # even when switched on, nothing is sent
    assert not hasattr(license, "activate")                    # the Enterprise key is gone (upstream 2.3)
    with pytest.raises(feedback.FeedbackError):
        feedback.send("someone@example.org", "bug", "hello")
    with pytest.raises(community.PackageError):
        community._get(community.SITE + "/api/listings.json", 1000)
    assert license._move_to_git(None)["moved"] is False
