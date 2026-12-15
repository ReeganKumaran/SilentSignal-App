"""Post a development update to the team's Telegram dev group: what changed (and why) + screenshots.

    make share NOTE="Fixed the baseline bug; calibration now rejects non-calm data"
    make share-draft                          # build it, show it, send nothing

What goes into the post:
  * a header with who is sharing and the branch
  * your note (the "why"), if given
  * the commits since the last shared update, and the changed areas with line counts
  * uncommitted work, if any
  * screenshots of the running dashboard (headless Edge via Playwright), plus any --image files

Sends through a bot if TELEGRAM_DEV_BOT_TOKEN / TELEGRAM_DEV_CHAT_ID are in .env
(.github/scripts/setup_telegram_dev.sh fills them in), otherwise as your own Telegram account
(make tg-login, make tg-chats; see devtools/telegram_user.py). Force one with --via bot|user.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from silentsignal.config import _str  # noqa: E402  (loads .env)

MARKER = ROOT / ".git" / "silentsignal-last-share"
OUT_DIR = ROOT / "data" / "share"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
AREAS = [  # first match wins
    ("Dashboard", ("web/",)),
    ("Pi bedside unit", ("pi/",)),
    ("Training & metrics", ("training/",)),
    ("Tests", ("tests/",)),
    ("Docs", ("docs/", "README.md")),
    ("CI & dev tools", (".github/", "devtools/", "Makefile", "requirements.txt", "pytest.ini", ".gitignore",
                        ".env.example")),
    ("Backend", ("silentsignal/",)),
]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def last_shared() -> str | None:
    if MARKER.exists():
        sha = MARKER.read_text().strip()
        try:
            git("cat-file", "-e", f"{sha}^{{commit}}")
            return sha
        except subprocess.CalledProcessError:
            return None
    return None


def area_of(path: str) -> str:
    for name, prefixes in AREAS:
        if any(path == p or path.startswith(p) for p in prefixes):
            return name
    return "Other"


def repo_url() -> str | None:
    try:
        url = git("remote", "get-url", "origin")
    except subprocess.CalledProcessError:
        return None
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    return f"https://github.com/{m.group(1)}" if m else None


def build_text(since: str | None, note: str) -> tuple[str, int]:
    head = git("rev-parse", "--short", "HEAD")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    who = git("config", "user.name") or "a developer"
    rng = f"{since}..HEAD" if since else "HEAD"
    commits = [ln.split("\t", 2) for ln in git("log", "--no-merges", "--format=%h\t%an\t%s", rng).splitlines() if ln]

    numstat = git("diff", "--numstat", since or EMPTY_TREE, "HEAD")
    areas: dict[str, list[int]] = {}
    for ln in numstat.splitlines():
        add, rem, path = ln.split("\t", 2)
        a = areas.setdefault(area_of(path), [0, 0, 0])
        a[0] += 1
        a[1] += int(add) if add.isdigit() else 0
        a[2] += int(rem) if rem.isdigit() else 0

    dirty = [ln[3:] for ln in git("status", "--porcelain").splitlines() if ln and not ln[3:].startswith("data/")]

    lines = [f"🛠 SilentSignal update · {branch} @ {head} · shared by {who}",
             datetime.now().strftime("%a %d %b %Y, %H:%M")]
    if note:
        lines += ["", "📝 " + note.strip()]
    if commits:
        shown = commits[:15]
        lines += ["", f"Commits ({len(commits)}" + (" since the last update):" if since else " so far):")]
        lines += [f"• {h} {s[:110]} ({a})" for h, a, s in shown]
        if len(commits) > len(shown):
            lines.append(f"  … and {len(commits) - len(shown)} earlier")
    else:
        lines += ["", "No new commits since the last update."]
    if areas:
        lines += ["", "What changed:"]
        for name, (n, add, rem) in sorted(areas.items(), key=lambda kv: -(kv[1][1] + kv[1][2])):
            lines.append(f"• {name}: {n} file{'s' * (n != 1)} (+{add} / -{rem})")
    if dirty:
        lines += ["", f"Work in progress (not committed yet): {len(dirty)} file{'s' * (len(dirty) != 1)}"]
    url = repo_url()
    if url:
        lines += ["", f"{url}/compare/{since[:7]}...{head}" if since else f"{url}/commits/{branch}"]
    return "\n".join(lines), len(commits)


def capture_dashboard(url: str, out: Path, wait_s: float) -> list[Path]:
    """Screenshots of the running dashboard (ward + bed view, and the event timeline)."""
    from playwright.sync_api import sync_playwright

    shots: list[Path] = []
    with sync_playwright() as p:
        browser = None
        for channel in ("msedge", "chrome", None):
            try:
                browser = p.chromium.launch(channel=channel, headless=True) if channel else p.chromium.launch(headless=True)
                break
            except Exception:
                continue
        if browser is None:
            print("no browser available for screenshots (install Edge or Chrome)")
            return shots
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1.5)
        try:
            page.goto(url, timeout=10000)
            page.wait_for_selector(".banner", timeout=15000)  # first live frame has arrived
        except Exception:
            print(f"dashboard not reachable at {url} (start it with `make run` or `make sim`); no screenshots")
            browser.close()
            return shots
        page.wait_for_timeout(int(wait_s * 1000))  # let the chart fill in
        top = out / "1-dashboard.png"
        page.screenshot(path=str(top))
        shots.append(top)
        timeline = page.locator("ol.timeline")
        if timeline.count():
            timeline.first.scroll_into_view_if_needed()
            t = out / "2-timeline.png"
            page.locator("section.panel", has=timeline).first.screenshot(path=str(t))
            shots.append(t)
        browser.close()
    return shots


def send(text: str, images: list[Path], token: str, chat_id: str) -> None:
    import json

    import httpx

    api = f"https://api.telegram.org/bot{token}"
    r = httpx.post(f"{api}/sendMessage", json={"chat_id": chat_id, "text": text[:4096],
                                                "disable_web_page_preview": True}, timeout=20)
    if r.status_code != 200 or not r.json().get("ok"):
        raise SystemExit(f"Telegram sendMessage failed: {r.json().get('description', r.status_code)}")
    if not images:
        return
    media, files = [], {}
    for i, img in enumerate(images[:10]):
        key = f"img{i}"
        media.append({"type": "photo", "media": f"attach://{key}",
                      **({"caption": "SilentSignal dashboard"} if i == 0 else {})})
        files[key] = (img.name, img.read_bytes(), "image/png" if img.suffix == ".png" else "image/jpeg")
    r = httpx.post(f"{api}/sendMediaGroup", data={"chat_id": chat_id, "media": json.dumps(media)},
                   files=files, timeout=60)
    if r.status_code != 200 or not r.json().get("ok"):
        raise SystemExit(f"Telegram sendMediaGroup failed: {r.json().get('description', r.status_code)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--note", default="", help="one or two lines on what you changed and why")
    ap.add_argument("--image", action="append", default=[], help="extra screenshot to attach (repeatable)")
    ap.add_argument("--since", help="git ref to summarise from (default: the last shared update)")
    ap.add_argument("--all", action="store_true", help="summarise the whole history (first post)")
    ap.add_argument("--url", default="http://localhost:8000", help="dashboard to screenshot")
    ap.add_argument("--no-screens", action="store_true", help="don't screenshot the dashboard")
    ap.add_argument("--wait", type=float, default=4.0, help="seconds to let the dashboard update before shooting")
    ap.add_argument("--draft", action="store_true", help="build and save the post, send nothing")
    ap.add_argument("--via", choices=["auto", "bot", "user"], default="auto",
                    help="auto: the bot if configured in .env, otherwise your own account (make tg-login)")
    args = ap.parse_args()

    since = None if args.all else (args.since or last_shared())
    text, n_commits = build_text(since, args.note)
    out = OUT_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    images = [] if args.no_screens else capture_dashboard(args.url, out, args.wait)
    for extra in args.image:
        p = Path(extra).expanduser()
        if p.is_file():
            images.append(p)
        else:
            print(f"skipping missing image {extra}")
    (out / "message.txt").write_text(text)

    print(text)
    print(f"\n{len(images)} screenshot(s):")
    for img in images:
        print(f"  {img}")
    if args.draft:
        print(f"\nDRAFT only, nothing sent. Saved in {out}")
        return

    token, chat = _str("TELEGRAM_DEV_BOT_TOKEN"), _str("TELEGRAM_DEV_CHAT_ID")
    import telegram_user  # devtools/telegram_user.py: posts as your own account

    use_bot = args.via == "bot" or (args.via == "auto" and token and chat)
    if use_bot:
        if not token or not chat:
            raise SystemExit("\nTELEGRAM_DEV_BOT_TOKEN / TELEGRAM_DEV_CHAT_ID are not set in .env "
                             "(run: bash .github/scripts/setup_telegram_dev.sh)")
        send(text, images, token, chat)
    elif args.via == "user" or telegram_user.ready():
        telegram_user.send_update(text, images)
    else:
        raise SystemExit("\nNo Telegram sender set up. Either a bot (bash .github/scripts/setup_telegram_dev.sh) "
                         "or your own account (make tg-login, then make tg-chats).")
    MARKER.write_text(git("rev-parse", "HEAD"))
    print(f"\nPosted to the dev group ({n_commits} commit(s), {len(images)} screenshot(s)).")


if __name__ == "__main__":
    main()
