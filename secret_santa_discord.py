#!/usr/bin/env python3
"""Secret Santa draw + Discord DMs via a bot.

Same config, draw and message format as secret_santa.py - just delivered as Discord DMs instead of SMS.
Each participant needs a "discord_id" (their numeric Discord user ID). No third-party dependencies.

Usage:
    python3 secret_santa_discord.py                        # dry run - sends nothing
    python3 secret_santa_discord.py --hide                 # dry run without spoiling the draw
    python3 secret_santa_discord.py --test-to <your id>    # really send, but DM every message to this one user
    python3 secret_santa_discord.py --send                 # draw and really DM everyone
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from secret_santa import MESSAGE_KEYS, build_messages, draw, join, load_config, load_env

HERE = Path(__file__).resolve().parent
API = "https://discord.com/api/v10"
SNOWFLAKE = re.compile(r"^\d{17,20}$")
MAX_LEN = 2000  # Discord message limit


# --------------------------------------------------------------------------- discord

def api(token: str, method: str, path: str, payload: dict) -> dict:
    """Call the Discord REST API, retrying on rate limits."""
    for _ in range(5):
        req = urllib.request.Request(f"{API}{path}", data=json.dumps(payload).encode(), method=method)
        req.add_header("Authorization", f"Bot {token}")
        req.add_header("Content-Type", "application/json")
        # Discord (via Cloudflare) rejects the default Python user agent
        req.add_header("User-Agent", "DiscordBot (https://github.com/secret-santa, 1.0)")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            if e.code == 429:
                time.sleep(float(json.loads(body).get("retry_after", 1)) + 0.1)
                continue
            try:
                body = json.loads(body).get("message", body)
            except json.JSONDecodeError:
                pass
            hint = {
                401: " (bad DISCORD_BOT_TOKEN)",
                403: " (user has DMs from server members off, or shares no server with the bot)",
                404: " (unknown user ID)",
            }.get(e.code, "")
            raise RuntimeError(f"HTTP {e.code}: {body}{hint}") from None
    raise RuntimeError("Rate limited too many times")


def send_dm(token: str, user_id: str, content: str) -> str:
    channel = api(token, "POST", "/users/@me/channels", {"recipient_id": user_id})
    msg = api(token, "POST", f"/channels/{channel['id']}/messages", {"content": content})
    return msg["id"]


# --------------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description="Secret Santa draw with Discord DMs.")
    ap.add_argument("-c", "--config", default=HERE / "config.json", type=Path)
    ap.add_argument("--env", default=HERE / ".env", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--send", action="store_true", help="Actually send the DMs (default is a dry run).")
    mode.add_argument("--test-to", metavar="USER_ID",
                      help="Really send, but DM every message to this Discord user ID instead.")
    ap.add_argument("--hide", action="store_true",
                    help="Mask who drew whom in console output (so the organiser can play too).")
    ap.add_argument("--seed", help="Random seed, to reproduce the same draw (e.g. dry run then send).")
    ap.add_argument("-y", "--yes", action="store_true", help="Skip the confirmation prompt.")
    args = ap.parse_args()

    cfg = load_config(args.config, require_phone=False)
    for p in cfg["participants"]:
        p["discord_id"] = str(p.get("discord_id", "")).strip()
        if not SNOWFLAKE.match(p["discord_id"]):
            sys.exit(f"{p['name']}: needs a 'discord_id' (numeric user ID, e.g. \"123456789012345678\"). "
                     "Enable Developer Mode in Discord, then right-click the user > Copy User ID.")
    if args.test_to and not SNOWFLAKE.match(args.test_to):
        sys.exit("--test-to must be a numeric Discord user ID.")

    names = [p["name"] for p in cfg["participants"]]
    pairs = draw(names, cfg.get("exclusions", []), random.Random(args.seed))
    messages = build_messages(cfg, pairs)

    live = args.send or args.test_to
    banner = ("LIVE SEND" if args.send else f"TEST SEND -> {args.test_to}" if args.test_to
              else "DRY RUN (nothing will be sent)")
    print(f"\n=== {banner} ===  {len(messages)} participants\n")
    problems = 0
    hidden = MESSAGE_KEYS | {"phone", "discord_id"}
    for giver, recipient, parts in messages:
        to = args.test_to or giver["discord_id"]
        print(f"To {giver['name']} ({to}):")
        for kind, text in parts:
            if args.hide:  # mask the whole 'drawn' part and any mention of the recipient elsewhere
                if kind == "drawn":
                    text = "*****"
                for k, v in recipient.items():
                    if k not in hidden and str(v):
                        text = text.replace(str(v), "*****")
            print(f"  [{kind:>8}] " + text.replace("\n", "\n" + " " * 13))
        body = join(parts)
        if recipient["name"].lower() not in body.lower():
            print(f"  ⚠ WARNING: this message never mentions who {giver['name']} drew!")
        if len(body) > MAX_LEN:
            problems += 1
            print(f"  ✗ TOO LONG: {len(body)} chars (Discord max is {MAX_LEN})")
        print()

    if problems:
        sys.exit(f"{problems} message(s) exceed Discord's {MAX_LEN}-character limit - shorten them first.")
    if not live:
        print("Dry run complete. Re-run with --test-to <your user id> or --send to send for real.")
        return

    load_env(args.env)
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        sys.exit(f"Missing in {args.env}: DISCORD_BOT_TOKEN")

    if not args.yes:
        answer = input(f"Send {len(messages)} Discord DMs now? Type 'yes' to continue: ")
        if answer.strip().lower() != "yes":
            sys.exit("Aborted - nothing sent.")

    failures = 0
    for giver, _, parts in messages:
        to = args.test_to or giver["discord_id"]
        try:
            msg_id = send_dm(token, to, join(parts))
            print(f"  ✓ {giver['name']:<15} {to}  ({msg_id})")
        except Exception as e:  # keep going so one closed DM doesn't block everyone
            failures += 1
            print(f"  ✗ {giver['name']:<15} {to}  FAILED: {e}")

    if failures:
        sys.exit(f"\n{failures} DM(s) failed. Fix and resend those individually - "
                 "re-running will produce a NEW draw (unless you reuse --seed).")
    print("\nAll DMs sent. 🎅")


if __name__ == "__main__":
    main()
