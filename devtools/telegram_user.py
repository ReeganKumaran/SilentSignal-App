"""Post dev updates to Telegram from YOUR OWN account (Telegram user API via Telethon),
for when the account can't create a bot.

    make tg-login     # once: API id/hash from my.telegram.org, phone, login code (typed by you, hidden)
    make tg-chats     # pick the dev group the updates go to
    make share NOTE="what changed and why"   # posts text + screenshots as you
    make tg-logout    # sign this device out and delete the local session

Safety (your account can be limited or banned for automated spam):
  * the login session gives FULL access to your Telegram account. It lives in
    ~/.config/silentsignal/ (folder 0700, files 0600), outside the repo, never in git or CI.
  * posts go only to the one group you picked, only when someone runs `make share`,
    at most one post every MIN_INTERVAL_S seconds.
  * if Telegram answers with a flood wait, we stop and do NOT retry.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
from pathlib import Path

CONF_DIR = Path.home() / ".config" / "silentsignal"
SESSION = CONF_DIR / "telegram_user"          # Telethon adds ".session"
CONF = CONF_DIR / "telegram_user.json"        # api_id, api_hash, chat_id, chat_title (0600)
LAST_POST = CONF_DIR / "telegram_user.last_post"
MIN_INTERVAL_S = 120


def _secure_dir() -> None:
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONF_DIR, 0o700)


def _load() -> dict:
    return json.loads(CONF.read_text()) if CONF.exists() else {}


def _save(conf: dict) -> None:
    _secure_dir()
    CONF.write_text(json.dumps(conf, indent=2))
    os.chmod(CONF, 0o600)


def _lock_session_files() -> None:
    for p in CONF_DIR.glob("telegram_user.session*"):
        os.chmod(p, 0o600)


def _client(conf: dict):
    from telethon.sync import TelegramClient

    if not conf.get("api_id") or not conf.get("api_hash"):
        raise SystemExit("not logged in: run `make tg-login` first")
    return TelegramClient(str(SESSION), int(conf["api_id"]), conf["api_hash"],
                          device_model="SilentSignal dev tools", app_version="1.0")


def ready() -> bool:
    conf = _load()
    return bool(conf.get("api_id") and conf.get("chat_id") and Path(f"{SESSION}.session").exists())


def login() -> None:
    _secure_dir()
    conf = _load()
    print("Get these at https://my.telegram.org -> API development tools (create an app once).")
    api_id = input("api_id (a number): ").strip()
    api_hash = getpass.getpass("api_hash (hidden): ").strip()
    if not api_id.isdigit() or len(api_hash) < 16:
        raise SystemExit("that doesn't look like an api_id / api_hash pair")
    conf.update(api_id=int(api_id), api_hash=api_hash)
    _save(conf)
    client = _client(conf)
    # Telethon prompts for the phone number, the login code Telegram sends you, and your
    # 2-step verification password if you have one.
    client.start()
    me = client.get_me()
    client.disconnect()
    _lock_session_files()
    print(f"Logged in as {me.first_name or ''} (@{me.username or 'no username'}). "
          f"Session stored in {CONF_DIR} (only your user can read it).")
    print("Next: make tg-chats")


def choose_chat() -> None:
    conf = _load()
    client = _client(conf)
    client.connect()
    if not client.is_user_authorized():
        client.disconnect()
        raise SystemExit("not logged in: run `make tg-login` first")
    groups = [d for d in client.iter_dialogs(limit=300) if d.is_group]
    client.disconnect()
    if not groups:
        raise SystemExit("no groups found: create the dev group in Telegram first, then run this again")
    for i, d in enumerate(groups, 1):
        print(f"  {i:2d}) {d.name}")
    pick = input(f"Which group gets the SilentSignal dev updates? [1-{len(groups)}]: ").strip()
    if not pick.isdigit() or not 1 <= int(pick) <= len(groups):
        raise SystemExit("invalid choice")
    g = groups[int(pick) - 1]
    conf.update(chat_id=g.id, chat_title=g.name)
    _save(conf)
    print(f'Updates will go to "{g.name}". Try: make share-draft, then make share NOTE="..."')


def send_update(text: str, images: list[Path]) -> None:
    from telethon import errors

    conf = _load()
    if not conf.get("chat_id"):
        raise SystemExit("no dev group chosen: run `make tg-chats`")
    if LAST_POST.exists():
        wait = MIN_INTERVAL_S - (time.time() - float(LAST_POST.read_text() or 0))
        if wait > 0:
            raise SystemExit(f"posted less than {MIN_INTERVAL_S // 60} min ago; try again in {int(wait)} s "
                             "(rate limit protects your account)")
    client = _client(conf)
    client.connect()
    try:
        if not client.is_user_authorized():
            raise SystemExit("Telegram session expired: run `make tg-login` again")
        chat = conf["chat_id"]
        client.send_message(chat, text[:4096], parse_mode=None, link_preview=False)
        if images:
            client.send_file(chat, [str(p) for p in images[:10]], caption="SilentSignal dashboard", parse_mode=None)
    except errors.FloodWaitError as e:
        raise SystemExit(f"Telegram asked to wait {e.seconds} s before posting again; not retrying.")
    except errors.RPCError as e:
        raise SystemExit(f"Telegram refused the post: {e.__class__.__name__}")
    finally:
        client.disconnect()
    _secure_dir()
    LAST_POST.write_text(str(time.time()))
    print(f'Posted to "{conf.get("chat_title", chat)}" as you.')


def logout() -> None:
    conf = _load()
    if Path(f"{SESSION}.session").exists() and conf.get("api_id"):
        client = _client(conf)
        client.connect()
        if client.is_user_authorized():
            client.log_out()  # ends the session on Telegram's side too
        client.disconnect()
    for p in CONF_DIR.glob("telegram_user*"):
        p.unlink(missing_ok=True)
    print("Signed out and removed the local session and settings.")


def status() -> None:
    conf = _load()
    print("logged in:", Path(f"{SESSION}.session").exists(), "| dev group:", conf.get("chat_title", "not chosen"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["login", "chats", "logout", "status"])
    cmd = ap.parse_args().command
    {"login": login, "chats": choose_chat, "logout": logout, "status": status}[cmd]()


if __name__ == "__main__":
    sys.exit(main())
