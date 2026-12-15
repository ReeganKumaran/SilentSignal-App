#!/usr/bin/env bash
# Finds your Telegram dev group's chat id and saves the bot token + chat id to .env (for
# `make share`) and, optionally, as GitHub secrets (for the push notification workflow). The token is read from a hidden prompt and
# is never printed or written to disk.
#
#   bash .github/scripts/setup_telegram_dev.sh
set -euo pipefail

command -v gh >/dev/null || { echo "needs the GitHub CLI (gh)"; exit 1; }
command -v jq >/dev/null || { echo "needs jq"; exit 1; }

printf "Paste the bot token from @BotFather (input hidden): "
read -rs TOKEN
echo
[ -n "$TOKEN" ] || { echo "no token given"; exit 1; }

api() { curl -sS --max-time 20 "https://api.telegram.org/bot${TOKEN}/$1"; }

ME=$(api getMe)
if [ "$(jq -r '.ok' <<<"$ME")" != "true" ]; then
  echo "Telegram rejected that token: $(jq -r '.description // "unknown error"' <<<"$ME")"
  exit 1
fi
BOT=$(jq -r '.result.username' <<<"$ME")
echo "Token OK: bot @${BOT}"

echo
echo "Now, in Telegram:"
echo "  1. Add @${BOT} to your dev team group (if you haven't already)."
echo "  2. In that group, send:  /start@${BOT}"
read -rp "Press Enter when done... " _

UPD=$(api "getUpdates?allowed_updates=%5B%22message%22%2C%22my_chat_member%22%2C%22channel_post%22%5D")
if [ "$(jq -r '.ok' <<<"$UPD")" != "true" ]; then
  echo "getUpdates failed: $(jq -r '.description' <<<"$UPD")"
  echo "(If this bot also runs the SilentSignal server's Acknowledge button, stop the server or use a separate bot.)"
  exit 1
fi

# every group/channel the bot has seen (private chats skipped), de-duplicated
CHATS=$(jq -r '[.result[] | (.message.chat // .my_chat_member.chat // .channel_post.chat)
                | select(. != null and .type != "private")]
               | reverse | unique_by(.id) | .[] | "\(.id)\t\(.type)\t\(.title)"' <<<"$UPD")

if [ -z "$CHATS" ]; then
  echo "The bot hasn't seen any group yet. Make sure it's in the group, send /start@${BOT} there, and run this again."
  exit 1
fi

echo
echo "Groups the bot can see:"
i=0
while IFS=$'\t' read -r id type title; do
  i=$((i + 1))
  echo "  $i) $title  ($type, id $id)"
done <<<"$CHATS"

N=$(wc -l <<<"$CHATS" | tr -d ' ')
PICK=1
if [ "$N" -gt 1 ]; then
  read -rp "Which one is the dev group? [1-$N]: " PICK
fi
LINE=$(sed -n "${PICK}p" <<<"$CHATS")
CHAT_ID=$(cut -f1 <<<"$LINE")
TITLE=$(cut -f3 <<<"$LINE")
[ -n "$CHAT_ID" ] || { echo "invalid choice"; exit 1; }

echo
echo "Sending a test message to \"$TITLE\"..."
jq -n --arg c "$CHAT_ID" --arg t "✅ SilentSignal: this group will get a message on every push." \
  '{chat_id: $c, text: $t}' \
  | curl -sS -f -o /dev/null --max-time 20 -X POST -H "Content-Type: application/json" --data-binary @- \
      "https://api.telegram.org/bot${TOKEN}/sendMessage" \
  || { echo "could not post in that group (is the bot still a member?)"; exit 1; }

# local .env, for `make share` (updates or appends the two keys; .env is git-ignored)
ENV_FILE="$(git rev-parse --show-toplevel)/.env"
touch "$ENV_FILE"
set_env() {
  grep -v "^$1=" "$ENV_FILE" > "$ENV_FILE.tmp" || true
  printf '%s=%s\n' "$1" "$2" >> "$ENV_FILE.tmp"
  mv "$ENV_FILE.tmp" "$ENV_FILE"
}
set_env TELEGRAM_DEV_BOT_TOKEN "$TOKEN"
set_env TELEGRAM_DEV_CHAT_ID "$CHAT_ID"
chmod 600 "$ENV_FILE"
echo "Saved to .env for \`make share\`."

# GitHub secrets, for the push notification workflow
read -rp "Also enable a short Telegram message on every git push (GitHub secrets)? [Y/n] " YN
if [ "${YN:-Y}" != "n" ] && [ "${YN:-Y}" != "N" ]; then
  printf '%s' "$TOKEN"   | gh secret set TELEGRAM_BOT_TOKEN
  printf '%s' "$CHAT_ID" | gh secret set TELEGRAM_DEV_CHAT_ID
  echo "Saved TELEGRAM_BOT_TOKEN and TELEGRAM_DEV_CHAT_ID as GitHub secrets for $(gh repo view --json nameWithOwner -q .nameWithOwner)."
fi
echo "Share an update with screenshots: make share NOTE=\"what you changed and why\""
