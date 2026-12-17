# Secret Santa

Draws Secret Santa pairs (respecting exclusions) and tells each person who they've drawn, via Twilio SMS
(`secret_santa.py`), Discord DMs (`secret_santa_discord.py`) or pre-filled WhatsApp chats (`secret_santa_whatsapp.py`).
Pure Python standard library — no installs needed, except WhatsApp `--auto` mode (`pip install -r requirements.txt`).

## Setup

1. `cp .env.example .env` and fill in:
   ```
   TWILIO_ACCOUNT_SID=AC...
   TWILIO_AUTH_TOKEN=...
   TWILIO_FROM_NUMBER=+44...      # or a Messaging Service SID starting with MG
   ```
2. `cp config.example.json config.json` and edit it (see [Config](#config)).

## Usage

```bash
python3 secret_santa.py                                   # dry run - sends nothing
python3 secret_santa.py --hide                            # dry run without spoiling the draw
python3 secret_santa.py --seed xmas --test-to +447...     # send every message to your own phone
python3 secret_santa.py --seed xmas --send                # send to everyone for real
```

### Flags

| Flag | Default | Description |
|---|---|---|
| *(none)* | | **Dry run.** Draws and builds every message but sends nothing. |
| `--send` | off | Actually send each message to its participant. Asks you to type `yes` first. |
| `--test-to NUMBER` | off | Actually send, but deliver **every** message to `NUMBER` (E.164, e.g. `+447700900123`). Use this to preview on your own phone. Can't be combined with `--send`. |
| `--hide` | off | Mask the drawn person's name, details and `drawn` line in console output, so the organiser can take part. |
| `--seed VALUE` | random | Seed the draw so it's reproducible. Use the **same seed** for the dry run, test and real send to get the same pairs. |
| `-c`, `--config PATH` | `config.json` | Config file to use (e.g. `-c config.3.json`). |
| `--env PATH` | `.env` | File to load Twilio credentials from. Real environment variables take precedence. |
| `-y`, `--yes` | off | Skip the `yes` confirmation prompt when sending. |
| `-h`, `--help` | | Show help. |

> **Note:** every run without `--seed` produces a **new** draw. If a send partly fails, re-run with the same seed
> rather than a fresh draw, or people will receive conflicting assignments.

> **Note:** printing of the message text in the dry run is currently commented out in `secret_santa.py`
> (the `print(f"  [{kind:>15}] ...` line in `main`). Uncomment it to see full messages.

## Config

```json
{
  "budget": "£30",
  "date": "Friday 18th December",
  "header": "🎅 Secret Santa time! 🎅\n🎁 Gifts exchanged {date}",
  "default_greeting": "Hi {giver}!",
  "default_drawn": "You've drawn {recipient}!",
  "footer": "Budget: {budget}",
  "participants": [
    { "name": "Alice", "phone": "+447700900001", "greeting": "...", "drawn": "..." },
    { "name": "Bob",   "phone": "+447700900002" }
  ],
  "exclusions": [["Alice", "Bob"]]
}
```

Each text is built as:

```
{header}

{greeting}
{drawn}

{footer}
```

| Key | Where | Meaning |
|---|---|---|
| `header` | top level | Optional shared intro at the top of every message. Omitted if not set. |
| `greeting` | on the person **receiving** the text | Personalised opener. Falls back to `default_greeting`. |
| `drawn` | on the person **being drawn** | Shown to whoever draws them (who they are, gift hints). Falls back to `default_drawn`. |
| `footer` | top level | Closing line. Defaults to `Budget: {budget}` if `budget` is set; omitted otherwise. |
| `exclusions` | top level | Pairs who can't draw each other (in either direction). |

**Placeholders** usable in any message: `{giver}`, `{recipient}`, `{budget}`, `{date}`, plus any extra field on a
participant as `{giver_<field>}` / `{recipient_<field>}` (e.g. a `"hint"` field → `{recipient_hint}`).

The dry run warns if a message never mentions the drawn person's name.

## Discord version (`secret_santa_discord.py`)

Same config, draw and message format, but sends each person a **Discord DM** from a bot instead of an SMS.
No length/segment worries: Discord allows 2000 characters per message, and emoji are fine.

### Setup

1. Go to <https://discord.com/developers/applications> → **New Application** → **Bot** → **Reset Token**, and put
   the token in `.env`:
   ```
   DISCORD_BOT_TOKEN=...
   ```
2. Invite the bot to a server that **everyone in the draw is in**: go to **OAuth2 → URL Generator**, tick the `bot`
   scope (no permissions needed), and open the generated URL.
3. Add each person's Discord user ID to the config as a string (Discord settings → Advanced → enable **Developer Mode**,
   then right-click a user → **Copy User ID**):
   ```json
   { "name": "Alice", "discord_id": "123456789012345678", "greeting": "...", "drawn": "..." }
   ```
   `phone` isn't required for the Discord script, so one config can hold both.

### Flags

Identical to the SMS script, except `--test-to` takes a **Discord user ID** instead of a phone number:

```bash
python3 secret_santa_discord.py                                   # dry run
python3 secret_santa_discord.py --hide                            # dry run without spoiling the draw
python3 secret_santa_discord.py --seed xmas --test-to <your id>   # DM every message to yourself
python3 secret_santa_discord.py --seed xmas --send                # DM everyone for real
```

Unlike the SMS script, the Discord dry run **prints the full message text**. Use `--hide` if you're taking part.

### Troubleshooting

- `401`: the bot token is wrong.
- `403`: the person has "Allow direct messages from server members" turned off, or doesn't share a server with the bot.
- A brand-new bot may need to have connected to Discord once (shown as online) before it can send DMs. If every
  DM fails with a `40001`/`Unauthorized` error despite a correct token, that's the cause.

## WhatsApp version (`secret_santa_whatsapp.py`)

> **Just want the steps?** See [TLDR.md](TLDR.md).

WhatsApp can't be automated for personal accounts, so this script opens each person's chat in **WhatsApp Web** with
the message already typed. You check it and press send. Messages come from your own WhatsApp, with no verification,
cost or length limits, and emoji are fine. Uses the same config (`phone` numbers) as the SMS script.

### Setup

Log in to <https://web.whatsapp.com> in your default browser by scanning the QR code from your iPhone
(WhatsApp → Settings → Linked Devices → Link a Device).

### Flags

| Flag | Description |
|---|---|
| *(none)* | **Dry run.** Shows every message, opens nothing. |
| `--open` | Step through participants: press Enter to open each chat with the message pre-filled, `s` to skip, `q` to quit. |
| `--links` | Print a `wa.me` link per person instead (opens the WhatsApp app if tapped on a phone). Contains the full messages. |
| `--auto` | **Hands-free and spoiler-free.** Sends each message via WhatsApp Web in a hidden browser, then "Delete for me" so you never see it. See [Automatic mode](#automatic-mode---auto). |
| `--show` | With `--auto`: show the browser window (needed for the first login, useful for debugging). |
| `--skip NAME ...` | Don't message these people, e.g. ones already sent in an earlier run with the same `--seed`. |
| `-y`, `--yes` | With `--auto`: skip the confirmation prompt. |
| `--test-to NUMBER` | Point every chat/link at this number, e.g. your own, to preview. WhatsApp's "Message yourself" chat works for this. |
| `--hide` | Mask who drew whom in the dry-run output. |
| `--seed VALUE` | Reproduce the same draw across runs. |
| `-c`, `--config PATH` | Config file to use. |

```bash
python3 secret_santa_whatsapp.py --hide --seed xmas                          # check it
python3 secret_santa_whatsapp.py --open --seed xmas --test-to +447...        # preview in your own chat
python3 secret_santa_whatsapp.py --open --seed xmas                          # send for real
```

> **Note:** with `--open` you press send yourself, so you **will see every message**, and so the whole draw. If you're
> taking part, use `--auto` instead.

> **Note:** always use `--seed`. If you quit partway, re-running with the same seed gives the same draw, so you can
> carry on from where you stopped by skipping (`s`, or `--skip`) the people already sent.

### Automatic mode (`--auto`)

Uses [Playwright](https://playwright.dev/python/) to drive its own Chromium browser: it opens each chat, presses send,
waits for the tick, then **Delete for me** (the recipient keeps the message). It never prints message text.

```bash
pip install -r requirements.txt && playwright install chromium     # one-off, ~150 MB

python3 secret_santa_whatsapp.py --auto --show --seed xmas --test-to +447...   # 1st run: scan QR, test on yourself
python3 secret_santa_whatsapp.py --auto --seed xmas                           # real send, hidden browser
```

- **First run** opens a visible browser window: scan the QR code with your iPhone (WhatsApp → Settings → Linked Devices).
  The login is saved in `.whatsapp-session/` (gitignored; delete the folder to log out), so later runs are hidden.
- If a **send** fails, it stops and prints the exact `--skip ...` to resume with the same seed.
  If a **delete** fails, it carries on and tells you which chats still show the message.
- "Delete for me" on WhatsApp Web **may not sync to your iPhone**, so test with `--test-to` first and check your phone.
  While it runs, avoid looking at your phone's chat list.
- WhatsApp Web changes its page often. If it can't find a button, it stops with an error rather than guessing;
  run with `--show` to see what's happening. It expects WhatsApp in **English**.
- Automating a personal account is against WhatsApp's terms. A handful of messages is very low risk, but not zero.

## SMS length and cost

- Plain text (GSM-7): 160 chars in one segment, or 153 per segment when split.
- **Any emoji or non-Latin character** (e.g. Cyrillic) switches the whole message to UCS-2: 70 chars, or 67 per
  segment when split. This roughly triples the segment count.
- **Twilio trial accounts** prepend `Sent from your Twilio trial account - ` (38 chars), can only text verified
  numbers, and reject messages over a segment cap (error `30044`). The cap was 3 segments in testing.
- Each segment is billed as one SMS (UK: ~$0.056/segment at time of writing).

`config.3.json`, `config.5.json` and `config.7.json` are trimmed variants sized to fit within 3, 5 and 7 segments.
