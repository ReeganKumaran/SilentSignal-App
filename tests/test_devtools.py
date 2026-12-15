"""devtools/telegram_user.py against a fake Telegram client (no network, no real account)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "devtools"))
import telegram_user as tu  # noqa: E402


class FakeClient:
    sent: list = []
    flood = False

    def connect(self): pass
    def disconnect(self): pass
    def is_user_authorized(self): return True

    def send_message(self, chat, text, **kw):
        if FakeClient.flood:
            from telethon import errors
            raise errors.FloodWaitError(request=None, capture=42)
        FakeClient.sent.append(("text", chat, text, kw))

    def send_file(self, chat, files, **kw):
        FakeClient.sent.append(("files", chat, files, kw))


@pytest.fixture()
def conf(tmp_path, monkeypatch):
    monkeypatch.setattr(tu, "CONF_DIR", tmp_path)
    monkeypatch.setattr(tu, "CONF", tmp_path / "telegram_user.json")
    monkeypatch.setattr(tu, "LAST_POST", tmp_path / "telegram_user.last_post")
    monkeypatch.setattr(tu, "SESSION", tmp_path / "telegram_user")
    monkeypatch.setattr(tu, "_client", lambda conf: FakeClient())
    FakeClient.sent, FakeClient.flood = [], False
    tu._save({"api_id": 1, "api_hash": "x" * 32, "chat_id": -100123, "chat_title": "SilentSignal Dev"})
    (tmp_path / "telegram_user.session").write_text("")
    return tmp_path


def test_posts_plain_text_and_album_then_rate_limits(conf, tmp_path):
    img = tmp_path / "1.png"
    img.write_bytes(b"png")
    assert tu.ready()
    tu.send_update("Fix *bold* _x_ `y`", [img])
    kinds = [s[0] for s in FakeClient.sent]
    assert kinds == ["text", "files"]
    assert FakeClient.sent[0][3]["parse_mode"] is None            # commit text is never parsed as markdown
    assert FakeClient.sent[0][1] == -100123                       # only the chosen group
    assert (conf / "telegram_user.json").stat().st_mode & 0o777 == 0o600
    with pytest.raises(SystemExit, match="rate limit"):
        tu.send_update("again", [])                               # second post within 2 min is refused
    assert len(FakeClient.sent) == 2


def test_flood_wait_stops_without_retry(conf):
    FakeClient.flood = True
    with pytest.raises(SystemExit, match="wait 42 s"):
        tu.send_update("hi", [])
    assert FakeClient.sent == []
    assert not (conf / "telegram_user.last_post").exists()
