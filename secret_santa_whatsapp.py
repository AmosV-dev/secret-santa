#!/usr/bin/env python3
"""Secret Santa draw + pre-filled WhatsApp links.

Same config, draw and message format as secret_santa.py. WhatsApp can't be automated for personal accounts,
so this opens each person's chat with the message already typed - you just press send.
Works with WhatsApp Web (web.whatsapp.com, linked to your phone) in your browser. Only --auto needs a dependency (playwright).

Usage:
    python3 secret_santa_whatsapp.py --auto --seed x       # send + 'delete for me' automatically (needs playwright)
    python3 secret_santa_whatsapp.py                       # dry run - shows messages, opens nothing
    python3 secret_santa_whatsapp.py --hide                # dry run without spoiling the draw
    python3 secret_santa_whatsapp.py --open --test-to +44  # step through every message, all to your own chat
    python3 secret_santa_whatsapp.py --open                # step through each person's chat, press send in each
    python3 secret_santa_whatsapp.py --links               # print wa.me links instead (e.g. to open on a phone)
"""

from __future__ import annotations

import argparse
import random
import re
import sys
import urllib.parse
import webbrowser
from pathlib import Path

from secret_santa import E164, MESSAGE_KEYS, build_messages, draw, join, load_config

HERE = Path(__file__).resolve().parent


def web_link(phone: str, text: str) -> str:
    """Opens straight into WhatsApp Web with the message pre-filled."""
    q = urllib.parse.urlencode({"phone": phone.lstrip("+"), "text": text}, quote_via=urllib.parse.quote)
    return f"https://web.whatsapp.com/send?{q}"


def wa_me_link(phone: str, text: str) -> str:
    """Universal link - opens the WhatsApp app on a phone, or a landing page on desktop."""
    return f"https://wa.me/{phone.lstrip('+')}?text={urllib.parse.quote(text)}"


# --------------------------------------------------------------------------- --auto (Playwright)

SESSION_DIR = HERE / ".whatsapp-session"  # saved WhatsApp Web login - keep private, it's gitignored
# A normal desktop Chrome user agent: WhatsApp Web refuses to load for "HeadlessChrome".
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
HEADLESS_VIEWPORT = {"width": 1280, "height": 900}
LOGGED_IN = "#pane-side, div[aria-label='Chat list']"
COMPOSER = "footer div[contenteditable='true']"
# Message rows carry a data-id; your own messages contain a hidden "You:" label (checked Dec 2026).
OUTGOING = "div[data-id]:has([aria-label='You:'])"
SENT_TICKS = "[aria-label=' Sent '], [aria-label=' Delivered '], [aria-label=' Read ']"
LAST_OUT_ID_JS = "sel => { const r = document.querySelectorAll(sel); return r.length ? r[r.length - 1].getAttribute('data-id') : null; }"
INVALID_NUMBER = "text=/phone number shared via url is invalid/i"


class AutoError(RuntimeError):
    pass


def redact(e: Exception) -> str:
    """First line of an error, with the message text (in the URL's text= param) blanked out."""
    return re.sub(r"text=[^\s&\"']*", "text=<hidden>", str(e).splitlines()[0] if str(e) else repr(e))


def auto_send(messages: list, test_to: str | None, show: bool) -> None:
    """Send each message via WhatsApp Web, then 'Delete for me' so the organiser never sees it.

    Never prints message text. Stops at the first send failure; a delete failure is reported and skipped.
    """
    try:
        from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright
    except ImportError:
        sys.exit("--auto needs Playwright:\n  pip install playwright && playwright install chromium")

    first_login = not SESSION_DIR.exists()
    headless = not (show or first_login)

    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(SESSION_DIR), headless=headless, user_agent=USER_AGENT,
            # Hidden: fixed page size. Visible: fit the real monitor (maximised window, page follows it).
            **({"viewport": HEADLESS_VIEWPORT} if headless else {"no_viewport": True, "args": ["--start-maximized"]}),
            locale="en-GB",
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(30_000)

        # ---- log in
        page.goto("https://web.whatsapp.com")
        try:
            page.wait_for_selector(LOGGED_IN, timeout=20_000)
        except PWTimeout:
            if headless:
                ctx.close()
                sys.exit("Not logged in to WhatsApp Web. Re-run with --auto --show to scan the QR code.")
            print("Scan the QR code in the browser window: iPhone WhatsApp > Settings > Linked Devices.")
            try:
                page.wait_for_selector(LOGGED_IN, timeout=180_000)
            except PWTimeout:
                ctx.close()
                sys.exit("Timed out waiting for the QR code to be scanned.")
        print("Logged in. Loading chats...")
        page.wait_for_timeout(5_000)  # let WhatsApp finish syncing before navigating

        # ---- send + delete each
        done, undeleted = [], []
        for i, (giver, _, parts) in enumerate(messages, 1):
            name, to = giver["name"], test_to or giver["phone"]
            label = f"[{i}/{len(messages)}] {name:<10}"
            try:
                msg_id = send_one(page, to, join(parts), PWTimeout)
            except Exception as e:  # AutoError, or any unexpected Playwright error
                e = redact(e)
                print(f"{label} ✗ NOT SENT: {e}")
                print(f"\nStopped. Sent so far: {', '.join(done) or 'none'}.")
                if done:
                    print(f"Resume with the SAME --seed plus: --skip {' '.join(repr(n) for n in done)}")
                break
            try:
                delete_for_me(page, msg_id, PWTimeout)
                print(f"{label} ✓ sent + deleted for you")
            except Exception as e:
                e = redact(e)
                undeleted.append(name)
                print(f"{label} ✓ sent, ✗ NOT deleted ({e}) - delete it yourself without reading it")
            done.append(name)
            page.wait_for_timeout(2_000)

        ctx.close()

    if undeleted:
        print(f"\nStill visible in your chats: {', '.join(undeleted)}")
    if len(done) == len(messages):
        print("\nAll messages sent. 🎅  Check your iPhone too - 'Delete for me' may not sync to the phone.")


def send_one(page, to: str, text: str, PWTimeout) -> str:
    """Send the pre-filled message and return its data-id once it has at least one tick."""
    page.goto(web_link(to, text))
    try:
        page.locator(COMPOSER).or_(page.locator(INVALID_NUMBER)).first.wait_for(timeout=45_000)
    except PWTimeout:
        raise AutoError("chat didn't open (WhatsApp Web layout may have changed)") from None
    if page.locator(INVALID_NUMBER).count():
        raise AutoError(f"{to} isn't on WhatsApp")

    page.wait_for_function(  # wait for the pre-filled text to land in the box
        "sel => (document.querySelector(sel)?.innerText || '').trim().length > 0", arg=COMPOSER,
        timeout=15_000,
    )
    page.wait_for_timeout(1_500)  # let the chat history render so we know the previous last message
    before_id = page.evaluate(LAST_OUT_ID_JS, OUTGOING)
    page.locator(COMPOSER).click()
    page.keyboard.press("End")
    page.keyboard.press("Enter")

    try:  # the last outgoing message changes to our new one...
        page.wait_for_function(
            f"([sel, prev]) => ({LAST_OUT_ID_JS})(sel) !== prev", arg=[OUTGOING, before_id], timeout=15_000)
    except PWTimeout:
        raise AutoError("message didn't appear in the chat after pressing send") from None
    msg_id = page.evaluate(LAST_OUT_ID_JS, OUTGOING)
    try:  # ...and gets at least one tick (i.e. it reached WhatsApp's servers)
        page.locator(f"div[data-id='{msg_id}']").locator(SENT_TICKS).first.wait_for(timeout=30_000)
    except PWTimeout:
        raise AutoError("message is stuck pending (no tick) - check your phone's connection") from None
    return msg_id


def delete_for_me(page, msg_id: str, PWTimeout) -> None:
    """Message menu > Delete puts WhatsApp into select mode (our message pre-ticked), then the bin
    button, then 'Delete for me'. Refuses to press the bin unless exactly our message is ticked."""
    row = page.locator(f"div[data-id='{msg_id}']")

    def bail(reason: str):
        cancel = page.get_by_role("button", name="Cancel delete")
        if cancel.count():
            cancel.first.evaluate("e => e.click()")
        page.keyboard.press("Escape")
        raise AutoError(reason)

    try:
        row.locator("[data-testid='msg-container']").first.click(button="right")
        item = page.get_by_role("menuitem", name="Delete", exact=True)
        item.wait_for(timeout=10_000)
        # The menu opens below the newest message (off the bottom of the page), so a real mouse
        # click can't reach it. A DOM click works wherever it is.
        item.evaluate("e => e.click()")
        bin_button = page.get_by_role("button", name="Delete", exact=True)
        bin_button.wait_for(timeout=10_000)
    except PWTimeout:
        bail("couldn't open WhatsApp's delete/select mode")

    # Safety: exactly one message ticked, and it's ours.
    state = page.evaluate("""mid => {
        const ticked = [...document.querySelectorAll('input[type=checkbox]')].filter(c => c.checked);
        const row = document.querySelector(`div[data-id='${mid}']`);
        const ours = row && [...row.parentElement.querySelectorAll('input[type=checkbox]')].some(c => c.checked);
        return {ticked: ticked.length, ours: !!ours};
    }""", msg_id)
    if state["ticked"] != 1 or not state["ours"]:
        bail(f"selection looked wrong ({state['ticked']} ticked, ours={state['ours']}) - nothing deleted")

    try:
        try:
            bin_button.click(timeout=5_000)
        except PWTimeout:
            bin_button.evaluate("e => e.click()")
        confirm = page.get_by_role("button", name=re.compile(r"delete for me", re.I))
        confirm.wait_for(timeout=10_000)
        confirm.first.click()
    except PWTimeout:
        bail("couldn't find the 'Delete for me' button")
    try:  # 'Delete for me' removes the message entirely
        row.wait_for(state="detached", timeout=10_000)
    except PWTimeout:
        raise AutoError("clicked 'Delete for me' but the message is still there") from None


# --------------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description="Secret Santa draw with pre-filled WhatsApp links.")
    ap.add_argument("-c", "--config", default=HERE / "config.json", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--open", action="store_true",
                      help="Open each person's WhatsApp Web chat in turn with the message pre-filled.")
    mode.add_argument("--links", action="store_true", help="Print a wa.me link for each person.")
    mode.add_argument("--auto", action="store_true",
                      help="Send automatically via WhatsApp Web (Playwright), then 'Delete for me' each message.")
    ap.add_argument("--show", action="store_true",
                    help="With --auto: show the browser window (needed for the first QR-code login).")
    ap.add_argument("--skip", nargs="+", default=[], metavar="NAME",
                    help="Don't message these people (e.g. already sent in an earlier run with the same --seed).")
    ap.add_argument("-y", "--yes", action="store_true", help="With --auto: skip the confirmation prompt.")
    ap.add_argument("--test-to", metavar="NUMBER",
                    help="Point every link at this number instead (e.g. your own, to preview).")
    ap.add_argument("--hide", action="store_true",
                    help="Mask who drew whom in the dry-run output (so the organiser can play too).")
    ap.add_argument("--seed", help="Random seed, to reproduce the same draw (e.g. dry run then send).")
    args = ap.parse_args()

    if args.test_to:
        args.test_to = args.test_to.replace(" ", "")
        if not E164.match(args.test_to):
            sys.exit("--test-to must be E.164 format, e.g. +447700900123")

    cfg = load_config(args.config)
    names = [p["name"] for p in cfg["participants"]]
    pairs = draw(names, cfg.get("exclusions", []), random.Random(args.seed))
    messages = build_messages(cfg, pairs)
    unknown = set(args.skip) - set(names)
    if unknown:
        sys.exit(f"--skip: unknown name(s): {', '.join(sorted(unknown))}")
    if args.skip and (args.open or args.links or args.auto):
        messages = [m for m in messages if m[0]["name"] not in args.skip]

    # ------------------------------------------------------------------ dry run
    if args.auto:
        if not args.seed:
            print("⚠ No --seed: if anything fails you won't be able to resume with the same draw.")
        target = f"ALL to {args.test_to}" if args.test_to else "to each person"
        if not args.yes:
            names_list = ", ".join(g["name"] for g, _, _ in messages)
            answer = input(f"Send {len(messages)} WhatsApp messages {target} ({names_list})? Type 'yes': ")
            if answer.strip().lower() != "yes":
                sys.exit("Aborted - nothing sent.")
        auto_send(messages, args.test_to, args.show)
        return

    if not (args.open or args.links):
        print(f"\n=== DRY RUN (nothing will be opened) ===  {len(messages)} participants\n")
        hidden = MESSAGE_KEYS | {"phone", "discord_id"}
        for giver, recipient, parts in messages:
            print(f"To {giver['name']} ({args.test_to or giver['phone']}):")
            for kind, text in parts:
                if args.hide:
                    if kind == "drawn":
                        text = "*****"
                    for k, v in recipient.items():
                        if k not in hidden and str(v):
                            text = text.replace(str(v), "*****")
                print(f"  [{kind:>8}] " + text.replace("\n", "\n" + " " * 13))
            if recipient["name"].lower() not in join(parts).lower():
                print(f"  ⚠ WARNING: this message never mentions who {giver['name']} drew!")
            print()
        print("Dry run complete. Re-run with --open (or --links) to send.")
        return

    # ------------------------------------------------------------------ print links
    if args.links:
        print("\n⚠ These links contain the full messages - anyone who sees them sees the draw.\n")
        for giver, _, parts in messages:
            print(f"{giver['name']}:\n  {wa_me_link(args.test_to or giver['phone'], join(parts))}\n")
        return

    # ------------------------------------------------------------------ step through chats
    print("\nMake sure WhatsApp Web is logged in (https://web.whatsapp.com - scan the QR code with your iPhone:")
    print("WhatsApp > Settings > Linked Devices). Each chat opens with the message typed; check it and press send.")
    print("⚠ You will see each message as it opens, so you'll see the draw.\n")
    sent, skipped = [], []
    for i, (giver, _, parts) in enumerate(messages, 1):
        to = args.test_to or giver["phone"]
        answer = input(f"[{i}/{len(messages)}] Enter = open chat for {giver['name']} ({to}), "
                       "s = skip, q = quit: ").strip().lower()
        if answer == "q":
            break
        if answer == "s":
            skipped.append(giver["name"])
            continue
        webbrowser.open(web_link(to, join(parts)))
        sent.append(giver["name"])

    print(f"\nOpened: {', '.join(sent) or 'none'}")
    remaining = [g["name"] for g, _, _ in messages if g["name"] not in sent]
    if remaining:
        print(f"Not opened: {', '.join(remaining)}")
        print("Re-run with the SAME --seed to get the same draw, or people will get conflicting assignments.")
    if not args.seed:
        print("(No --seed was used, so this exact draw can't be reproduced - save the chats you sent.)")


if __name__ == "__main__":
    main()
