"""Get a private Telegram chat ID without putting the BotFather token in history."""
from getpass import getpass
import os
import re
import sys
from urllib.parse import urlencode

from monitor import request_json


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN") or getpass("BotFather token (hidden): ")
    if not re.fullmatch(r"[0-9]{5,20}:[A-Za-z0-9_-]{20,100}", token):
        print("Bot token format invalid.", file=sys.stderr)
        return 2
    try:
        result = request_json(
            "https://api.telegram.org/bot" + token + "/getUpdates",
            data=urlencode({"allowed_updates": '["message"]'}).encode(),
        )
    except (OSError, ValueError):
        print("Unable to read Telegram updates. Verify bot/token and that it has no active webhook.", file=sys.stderr)
        return 1
    if not isinstance(result, dict) or result.get("ok") is not True:
        print("Telegram did not accept the request.", file=sys.stderr)
        return 1
    # Require a direct /start; group chats and unrelated conversations aren't candidates.
    chats = {chat["id"] for update in result.get("result", [])
             if (message := update.get("message")) and message.get("text") == "/start"
             and (chat := message.get("chat")) and chat.get("type") == "private"
             and type(chat.get("id")) is int}
    if len(chats) != 1:
        print("Send /start in your private chat with this new bot, then retry. Multiple candidate chats are not accepted.", file=sys.stderr)
        return 1
    print(chats.pop())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
