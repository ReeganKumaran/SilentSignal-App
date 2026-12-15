"""Type a secret into .env without showing it:  python -m silentsignal.set_key GEMINI_API_KEY"""
from __future__ import annotations

import getpass
import re
import sys

from silentsignal.config import ROOT

ALLOWED = ("GEMINI_API_KEY", "ELEVENLABS_API_KEY", "TWILIO_AUTH_TOKEN", "TELEGRAM_BOT_TOKEN")


def save(path, name: str, value: str) -> None:
    """Replace the first NAME= line (keeping its comment), or add one."""
    s = path.read_text()
    s, n = re.subn(rf"(?m)^{name}=[^\s#]*", lambda m: f"{name}={value}", s, count=1)
    path.write_text(s if n else s.rstrip("\n") + f"\n{name}={value}\n")


def main() -> None:
    name = sys.argv[1] if len(sys.argv) == 2 else ""
    if name not in ALLOWED:
        raise SystemExit("usage: python -m silentsignal.set_key " + " | ".join(ALLOWED))
    v = getpass.getpass(f"{name} (hidden): ").strip()
    if not re.fullmatch(r"[\w.:\-]{20,200}", v):
        raise SystemExit("that does not look like a key; nothing was saved")
    save(ROOT / ".env", name, v)
    print(f"{name} saved to .env")


if __name__ == "__main__":
    main()
