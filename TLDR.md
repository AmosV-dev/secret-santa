# TLDR: Secret Santa over WhatsApp

Messages come from **your own WhatsApp**. Pick a word for `--seed` (e.g. `xmas`) and use it in **every** command, so
every run gives the same draw.

## 1. Set up the people (once)

```bash
cp config.example.json config.json
```

Open `config.json` and put in everyone's `name` and `phone` (with country code, e.g. `+447700900123`).

## 2. Check it (sends nothing)

```bash
python3 secret_santa_whatsapp.py --seed xmas --hide
```

Check everyone is listed with the right number. `--hide` stops you seeing who drew whom.

## 3. Send it. Pick one option.

### A) You're taking part: send automatically and stay unspoiled

```bash
pip install playwright && playwright install chromium                          # once
python3 secret_santa_whatsapp.py --auto --show --seed xmas --test-to +447YOURNUMBER   # test: all messages go to you
python3 secret_santa_whatsapp.py --auto --seed xmas                                    # real send
```

- On the test run a browser window opens. Scan the QR code with your phone
  (WhatsApp → Settings → Linked Devices → Link a Device).
- Each message is sent, then deleted **on your side only**. The recipient keeps it.
- After the test, check your phone. If the deleted messages still show there, don't look at the chats.

### B) You're not taking part: press send yourself

1. Log in at <https://web.whatsapp.com> by scanning the QR code with your phone.
2. Run:
   ```bash
   python3 secret_santa_whatsapp.py --open --seed xmas
   ```
3. Press **Enter** and the person's chat opens with the message typed. Press send in WhatsApp, then go back to the
   terminal for the next person.

You will see every message, so you'll know the whole draw.

## If it stops halfway

Run the same command again with the **same seed**, and add the people who already got their message:

```bash
python3 secret_santa_whatsapp.py --auto --seed xmas --skip Alice Bob
```

`--auto` prints this exact command for you when it stops.

**Never change the seed after anyone has been messaged.** A new seed makes a new draw, and people would get
conflicting names.

---

More detail: see the WhatsApp section of [README.md](README.md).
