import asyncio
import sys
from types import SimpleNamespace

import pytest

from all_time_wrapped import desktop
from all_time_wrapped.spotify import session as sess


class FakeChromium:
    def __init__(self, available):
        self.available = available
        self.tried = []

    async def launch(self, **kwargs):
        ch = kwargs.get("channel")
        self.tried.append(ch)
        if ch not in self.available:
            raise RuntimeError(f"Chromium distribution '{ch}' is not found\nmore details")
        return SimpleNamespace(channel=ch)


def run(coro):
    return asyncio.run(coro)


def test_prefers_chrome_then_edge_then_own_chromium():
    pw = SimpleNamespace(chromium=FakeChromium({"msedge", None}))
    browser, name = run(sess.launch_browser(pw))
    assert browser.channel == "msedge" and name == "Microsoft Edge"
    assert pw.chromium.tried == ["chrome", "msedge"]


def test_downloads_chromium_when_nothing_is_installed(monkeypatch):
    fake = FakeChromium(set())
    installed = []

    def fake_install():
        installed.append(True)
        fake.available.add(None)

    monkeypatch.setattr(sess, "install_chromium", fake_install)
    browser, name = run(sess.launch_browser(SimpleNamespace(chromium=fake)))
    assert installed and browser.channel is None and "Chromium" in name


def test_explicit_channel_is_not_replaced():
    with pytest.raises(RuntimeError, match="No usable browser"):
        run(sess.launch_browser(SimpleNamespace(chromium=FakeChromium({None})), channel="msedge"))


@pytest.mark.skipif(sys.platform == "win32", reason="Windows shortcut needs PowerShell")
def test_shortcut_points_to_this_python(tmp_path):
    path = desktop.create_shortcut(tmp_path)
    text = path.read_text()
    assert sys.executable in text and "-m all_time_wrapped.cli web" in text
    assert path.stat().st_mode & 0o111
