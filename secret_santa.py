#!/usr/bin/env python3
"""Secret Santa draw + SMS notifications via Twilio.

No third-party dependencies: uses only the Python standard library.

Usage:
    python3 secret_santa.py                    # dry run (default) - prints every message, sends nothing
    python3 secret_santa.py --hide             # dry run, but mask who drew whom (so you can play too)
    python3 secret_santa.py --test-to +44...   # really send, but deliver EVERY message to this one number
    python3 secret_santa.py --send             # draw and really text everyone
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
E164 = re.compile(r"^\+[1-9]\d{6,14}$")
MESSAGE_KEYS = {"greeting", "drawn"}


# --------------------------------------------------------------------------- config

def load_env(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines, optional quotes). Real env vars win."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def load_config(path: Path, require_phone: bool = True) -> dict:
    if not path.exists():
        sys.exit(f"Config file not found: {path}\nCopy config.example.json to config.json and edit it.")
    cfg = json.loads(path.read_text())

    people = cfg.get("participants", [])
    if len(people) < 2:
        sys.exit("Need at least 2 participants.")

    names = [p.get("name", "").strip() for p in people]
    if any(not n for n in names):
        sys.exit("Every participant needs a 'name'.")
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        sys.exit(f"Duplicate participant names: {', '.join(sorted(dupes))}")

    for p in people if require_phone else []:
        phone = str(p.get("phone", "")).replace(" ", "")
        if not E164.match(phone):
            sys.exit(f"{p['name']}: phone '{p.get('phone')}' must be E.164 format, e.g. +447700900123")
        p["phone"] = phone

    for pair in cfg.get("exclusions", []):
        if len(pair) != 2 or any(n not in names for n in pair):
            sys.exit(f"Bad exclusion {pair}: must be 2 names that appear in participants.")

    if "default_message" in cfg:
        sys.exit("'default_message' has been renamed to 'header' - rename it in your config.")

    if any("message" in p for p in people):
        sys.exit("Per-person 'message' is no longer supported - use 'greeting' and 'drawn' instead.")

    return cfg


# --------------------------------------------------------------------------- draw

def draw(names: list[str], exclusions: list[list[str]], rng: random.Random) -> dict[str, str]:
    """Return {giver: recipient}. Nobody draws themselves or an excluded partner.

    Uses randomised backtracking, so it always finds a valid draw if one exists.
    """
    banned = {n: {n} for n in names}
    for a, b in exclusions:  # exclusions are symmetric
        banned[a].add(b)
        banned[b].add(a)

    givers = names[:]
    rng.shuffle(givers)
    # Most-constrained givers first makes backtracking fast.
    givers.sort(key=lambda g: -len(banned[g]))

    result: dict[str, str] = {}
    taken: set[str] = set()

    def solve(i: int) -> bool:
        if i == len(givers):
            return True
        giver = givers[i]
        options = [n for n in names if n not in banned[giver] and n not in taken]
        rng.shuffle(options)
        for r in options:
            result[giver] = r
            taken.add(r)
            if solve(i + 1):
                return True
            taken.discard(r)
            del result[giver]
        return False

    if not solve(0):
        sys.exit("No valid draw exists with these exclusions - try removing some.")
    return result


# --------------------------------------------------------------------------- messages

class _Missing(dict):
    def __missing__(self, key):  # unknown placeholders fail loudly in validation
        raise KeyError(key)


def render(template: str, giver: dict, recipient: dict, cfg: dict) -> str:
    fields = {
        "giver": giver["name"],
        "recipient": recipient["name"],
        "budget": cfg.get("budget", ""),
        "date": cfg.get("date", ""),
    }
    # Every extra key on a participant is available as {giver_<key>} / {recipient_<key>}
    for prefix, person in (("giver", giver), ("recipient", recipient)):
        for k, v in person.items():
            if k not in MESSAGE_KEYS:
                fields[f"{prefix}_{k}"] = v
    try:
        return template.format_map(_Missing(fields))
    except KeyError as e:
        sys.exit(
            f"Message for {giver['name']} uses unknown placeholder {{{e.args[0]}}}.\n"
            f"Available: {', '.join('{' + k + '}' for k in sorted(fields))}"
        )


def build_parts(cfg: dict, giver: dict, recipient: dict) -> list[tuple[str, str]]:
    """The message is: header \n\n greeting \n drawn \n\n footer.

    - header:   optional shared intro at the top (top-level "header" in the config)
    - greeting: set on the GIVER     (personalised to who's receiving the text)
    - drawn:    set on the RECIPIENT (shown to whoever draws that person)
    - footer:   shared closing line, defaults to "Budget: {budget}" when a budget is set
    Per-person values fall back to default_greeting / default_drawn. Empty parts are skipped.
    """
    templates = [
        ("header", cfg.get("header", "")),
        ("greeting", giver.get("greeting", cfg.get("default_greeting", ""))),
        ("drawn", recipient.get("drawn", cfg.get("default_drawn", ""))),
        ("footer", cfg.get("footer", "Budget: {budget}" if cfg.get("budget") else "")),
    ]
    return [(kind, render(t, giver, recipient, cfg)) for kind, t in templates if t]


def build_messages(cfg: dict, pairs: dict[str, str]) -> list[tuple[dict, dict, list[tuple[str, str]]]]:
    by_name = {p["name"]: p for p in cfg["participants"]}
    out = []
    for p in cfg["participants"]:  # keep config order for readable output
        recipient = by_name[pairs[p["name"]]]
        out.append((p, recipient, build_parts(cfg, p, recipient)))
    return out


def join(parts: list[tuple[str, str]]) -> str:
    out, prev = "", None
    for kind, text in parts:
        if out:  # blank line after the header and before the footer
            out += "\n\n" if prev == "header" or kind == "footer" else "\n"
        out += text.strip("\n")
        prev = kind
    return out


# --------------------------------------------------------------------------- twilio

def send_sms(sid: str, token: str, sender: str, to: str, body: str) -> str:
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    params = {"To": to, "Body": body}
    if sender.startswith("MG"):
        params["MessagingServiceSid"] = sender
    else:
        params["From"] = sender
    req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode(), method="POST")
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
    req.add_header("Authorization", f"Basic {auth}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)["sid"]
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        try:
            detail = json.loads(detail).get("message", detail)
        except json.JSONDecodeError:
            pass
        raise RuntimeError(f"HTTP {e.code}: {detail}") from None


# --------------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description="Secret Santa draw with Twilio SMS.")
    ap.add_argument("-c", "--config", default=HERE / "config.json", type=Path)
    ap.add_argument("--env", default=HERE / ".env", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--send", action="store_true", help="Actually send the texts (default is a dry run).")
    mode.add_argument("--test-to", metavar="NUMBER",
                      help="Really send, but deliver every message to this number instead.")
    ap.add_argument("--hide", action="store_true",
                    help="Mask recipient names in console output (so the organiser can play too).")
    ap.add_argument("--seed", help="Random seed, to reproduce the same draw (e.g. dry run then send).")
    ap.add_argument("-y", "--yes", action="store_true", help="Skip the confirmation prompt.")
    args = ap.parse_args()

    cfg = load_config(args.config)
    names = [p["name"] for p in cfg["participants"]]
    rng = random.Random(args.seed)
    pairs = draw(names, cfg.get("exclusions", []), rng)
    messages = build_messages(cfg, pairs)

    live = args.send or args.test_to
    if args.test_to and not E164.match(args.test_to.replace(" ", "")):
        sys.exit("--test-to must be E.164 format, e.g. +447700900123")

    banner = "LIVE SEND" if args.send else f"TEST SEND -> {args.test_to}" if args.test_to else "DRY RUN (nothing will be sent)"
    print(f"\n=== {banner} ===  {len(messages)} participants\n")
    for giver, recipient, parts in messages:
        to = args.test_to or giver["phone"]
        print(f"To {giver['name']} ({to}):")
        for kind, text in parts:
            if args.hide:  # mask the whole 'drawn' part and any mention of the recipient elsewhere
                if kind == "drawn":
                    text = "*****"
                for k, v in recipient.items():
                    if k not in MESSAGE_KEYS and k != "phone" and str(v):
                        text = text.replace(str(v), "*****")
            # print(f"  [{kind:>15}] " + text.replace("\n", "\n" + " " * 20))
        if recipient["name"].lower() not in join(parts).lower():
            print(f"  ⚠ WARNING: this message never mentions who {giver['name']} drew!")
        print()

    if not live:
        print("Dry run complete. Re-run with --test-to <your number> or --send to send for real.")
        return

    load_env(args.env)
    sid = os.environ.get("TWILIO_ACCOUNT_SID")
    token = os.environ.get("TWILIO_AUTH_TOKEN")
    sender = os.environ.get("TWILIO_FROM_NUMBER") or os.environ.get("TWILIO_MESSAGING_SERVICE_SID")
    missing = [k for k, v in {"TWILIO_ACCOUNT_SID": sid, "TWILIO_AUTH_TOKEN": token,
                              "TWILIO_FROM_NUMBER": sender}.items() if not v]
    if missing:
        sys.exit(f"Missing in {args.env}: {', '.join(missing)}")

    if not args.yes:
        answer = input(f"Send {len(messages)} SMS messages now? Type 'yes' to continue: ")
        if answer.strip().lower() != "yes":
            sys.exit("Aborted - nothing sent.")

    failures = 0
    for giver, _, parts in messages:
        to = args.test_to or giver["phone"]
        try:
            msg_sid = send_sms(sid, token, sender, to, join(parts))
            print(f"  ✓ {giver['name']:<15} {to}  ({msg_sid})")
        except Exception as e:  # keep going so one bad number doesn't block everyone
            failures += 1
            print(f"  ✗ {giver['name']:<15} {to}  FAILED: {e}")

    if failures:
        sys.exit(f"\n{failures} message(s) failed. Fix and resend those individually - "
                 "re-running will produce a NEW draw (unless you reuse --seed).")
    print("\nAll messages sent. 🎅")


if __name__ == "__main__":
    main()
