# Yad2 apartment alerts (Telegram + WhatsApp)

A personal bot that watches [Yad2](https://www.yad2.co.il) real-estate searches
and messages you when a **new** listing matches. It can also score sale
listings for how good a deal they are and send daily digest reports.

Alerts go to **Telegram** (recommended: free, no message cap) and/or
**WhatsApp** through Twilio. The bot runs on a Windows PC, because Yad2's bot
protection only lets a real, visible Chrome window through (see
[Anti-bot notes](#yad2-anti-bot-notes)).

## Features

- **New-listing alerts** for each search in `config.yaml`. The first run
  records what's already live without messaging you. After that you only hear
  about listings posted since the previous check.
- **Telegram commands** from your phone: check now, show current listings, or
  request a report, even while the bot is otherwise idle.
- **Bargain score (0-100)** on sale listings, comparing the price per m²
  against neighborhood benchmarks and the other listings in the same search.
- **Daily reports** listing the top-scored listings in Tel Aviv and Modi'in.
- **Price history**: every asking price the bot sees is recorded, so reports
  can show price drops.
- **Interactive chat mode** (WhatsApp and Telegram): users set filters by
  text and search on demand. Includes a stubbed free/premium membership model.

## How it works

```
config.yaml searches
        │
        ▼
Patchright + real Chrome (visible window) ──► Yad2 search page ──► listings
        │
        ▼
client-side city / neighborhood filter   (Yad2's feed is metro-wide)
        │
        ▼
seen.db ──► drop listings already alerted      prices.db ──► price history
        │
        ▼
bargain score ──► notifier ──► Telegram  (recipient "tg:<chat_id>")
                           └─► WhatsApp  (recipient "whatsapp:+972...")
```

Recipients are routed by prefix, so Telegram and WhatsApp users share the same
subscriber and dedup databases. Alerts from the `config.yaml` searches go to the
owner: Telegram when `TELEGRAM_ADMIN_CHAT_ID` is set, otherwise WhatsApp.

## Requirements

- Windows with **Google Chrome** installed, and a logged-in desktop session
  while the bot runs (the browser window must be visible).
- Python 3.9 or newer (developed on 3.9.10).
- Ideally an Israeli residential internet connection. Yad2 blocks data-center
  and foreign IPs far more often, so cloud servers and GitHub Actions don't work.

## Setup

### 1. Install

```powershell
cd yad2-whatsapp-bot
py -3.9 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Upgrade pip first. An old pip tries to compile `greenlet` from source, which
fails without the Microsoft C++ build tools.

The launcher `.bat` files all use `.venv\Scripts\python.exe`, so they work
regardless of which Python `py` or `python` points to.

### 2. Telegram (recommended)

1. In Telegram, message **@BotFather**, send `/newbot`, and follow the prompts.
   It replies with a token like `1234567890:AAE...`.
2. Copy `.env.example` to `.env` and set `TELEGRAM_BOT_TOKEN`.
3. Start the bot, open your new bot in Telegram, and send `/start`. If
   `TELEGRAM_ADMIN_CHAT_ID` is empty, the first person to message the bot
   becomes admin, and the log prints their chat id. Put that id in `.env` as
   `TELEGRAM_ADMIN_CHAT_ID` so it survives restarts.

### 3. WhatsApp through Twilio (optional)

1. Create an account at <https://www.twilio.com/try-twilio>.
2. In the console, open **Messaging → Try it out → Send a WhatsApp message**.
   Send the `join <two-words>` code shown there from your WhatsApp to the
   sandbox number.
3. In `.env`, fill in `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
   `TWILIO_FROM` (`whatsapp:+14155238886` for the sandbox) and `TWILIO_TO`
   (your number, as `whatsapp:+972...`).

Sandbox limits to know about:

- A trial account has a **daily message cap** (Twilio error 63038). The bot
  logs it and retries unsent alerts on the next run, but alerts stop for the
  day. This is the main reason Telegram is recommended.
- The sandbox expires after about 72 hours without activity. Send the `join`
  code again to reactivate it.

The config loader currently requires the four `TWILIO_*` variables to be set
even if you only use Telegram. When `TELEGRAM_ADMIN_CHAT_ID` is set, alerts,
reports and the trigger listener don't send anything through Twilio. Chat mode
is the exception: it reads the WhatsApp inbox at startup, so it needs working
Twilio credentials.

### 4. Configure your searches

Edit `config.yaml`. To get a `search_url`, set up the search on yad2.co.il
with the website's filters and copy the URL from the address bar.

```yaml
searches:
  - name: "Modiin 4+ rooms house/garden rent"
    search_url: "https://www.yad2.co.il/realestate/rent?city=1200&area=8&minRooms=4&property=3,5&price=0-13000"
    filter_city: "מודיעין מכבים רעות"
```

**Always set `filter_city`.** Yad2's feed is driven by the map area, not the
city parameter, so a Modi'in search also returns listings from nearby cities.
`filter_city` keeps only listings whose address city contains that text.
Server-side, Yad2 does apply the rooms, price, amenity and property-type
filters.

Useful URL values:

| Parameter | Values |
|-----------|--------|
| `property` | `1` apartment, `3` garden apartment, `5` private house / cottage, `6` roof / penthouse (comma-separated for several) |
| `city` | `5000` Tel Aviv, `1200` Modi'in-Maccabim-Re'ut, `3000` Jerusalem, `4000` Haifa, `8600` Ramat Gan |
| amenities | `balcony=1`, `parking=1`, `elevator=1`, `airConditioner=1`, `shelter=1` (ממ"ד) |

## Running it

| Command | What it does |
|---------|--------------|
| `.\.venv\Scripts\python.exe -m src.bot --once` | One check of all searches. Alerts new listings, then exits. |
| `... -m src.bot --once --dry-run -v` | Same, but logs instead of sending. |
| `... -m src.bot --test` | Sends the newest listing of the first search, to test the pipeline. |
| `... -m src.bot` | Checks every `poll_interval_seconds` until stopped. |
| `... -m src.bot --chat` | Interactive chat mode (see below). |
| `... -m src.trigger` | Telegram command listener (see below). |
| `... -m src.report [key] [--dry-run]` | Sends the bargain reports, or one report by key. |

A Chrome window opens during every check. This is expected, and the bot needs
the window to get past Yad2's bot check.

### Automatic schedule (Windows)

The setup this repo is built around:

| What | How | Launcher |
|------|-----|----------|
| Alerts at 09:00 and 19:00 | Task Scheduler tasks "Yad2 Bot Morning" / "Yad2 Bot Evening" | `run-once.bat` |
| Daily bargain reports at 09:00 | Task Scheduler task "Yad2 TLV bargain report" | `run-report.bat` |
| Telegram commands, always on | Shortcut "Yad2 Trigger" in the Startup folder | `run-trigger.bat` |

Create the scheduled tasks (adjust the path):

```powershell
schtasks /Create /F /TN "Yad2 Bot Morning" /TR "C:\path\to\yad2-whatsapp-bot\run-once.bat" /SC DAILY /ST 09:00
schtasks /Create /F /TN "Yad2 Bot Evening" /TR "C:\path\to\yad2-whatsapp-bot\run-once.bat" /SC DAILY /ST 19:00
schtasks /Create /F /TN "Yad2 TLV bargain report" /TR "C:\path\to\yad2-whatsapp-bot\run-report.bat" /SC DAILY /ST 09:00
```

For the trigger listener, put a shortcut to `run-trigger.bat` in
`shell:startup` (set it to run minimized). It restarts itself if it crashes.

Everything writes to `bot.log` in the project folder. Tasks only run while you
are logged in, because the browser needs your desktop. A missed run loses
nothing: the next run picks up every listing that's new since the last
successful check.

> Don't run the trigger listener and chat mode at the same time. Both read the
> same Telegram inbox and conflict (Telegram returns HTTP 409). Close the
> listener's window before starting `run-chat.bat`.

## Telegram commands (trigger listener)

The listener uses no browser and answers only the admin chat:

| Send | Result |
|------|--------|
| `run`, `check`, `poll`, `now` | Runs one check now. New listings arrive as alerts, then a summary ("X matching, Y new"). |
| `list`, `show`, `go`, `search` | Shows the current matches for each search, up to 8 each, without marking them as seen. |
| `report modiin [rent\|buy] [house\|penthouse] [count\|all]` | Bargain report for Modi'in. All words after the name are optional. |
| `report tlv ...` | The same for central and north Tel Aviv. |
| anything else | A short menu of the above. |

## Chat mode

`run-chat.bat` (or `-m src.bot --chat`) runs a full interactive bot on both
WhatsApp and Telegram. It also checks the `config.yaml` searches every
`poll_interval_seconds`. Users text commands such as:

- `rooms 3-4`, `price up to 7000` (or `4000-7000`)
- amenities: `balcony`, `parking`, `elevator`, `ac`, `mamad` (`no parking`
  removes one)
- `city רמת גן`, `hood פלורנטין`, or just a place name. If a name matches
  several neighborhoods, the bot lists them and you reply with numbers
  (`1,3`).
- a Yad2 search URL, to copy its filters
- `list` / `go` to search, `status`, `clear`, `help`
- `report ...`, the same as in the trigger listener

Membership (payments are a placeholder):

- **Free**: search on demand.
- **Premium**: also gets an automatic alert when a new listing matches the
  user's saved filters.
- `plan` shows membership and `upgrade` shows the payment link (placeholder).
- Admins (`TWILIO_TO` and `TELEGRAM_ADMIN_CHAT_ID`) grant premium with
  `grant <phone|tg:id|me> [days]`. A real payment provider's webhook should
  call `SubscriberStore.grant_premium`.

## Bargain score

Every sale alert includes a score, for example:

```
🎯 Bargain score: 87/100 — ₪41,300/m² vs ~₪48,000/m² expected (פלורנטין)
```

How `src/scoring.py` computes it:

1. **Benchmark model**: a researched ₪/m² figure for the neighborhood (city
   average as a fallback), adjusted for size, floor and elevator, condition,
   property type, parking, ממ"ד, balcony, storage, and private versus agency
   ads. Asking exactly the model price scores about 55, 10% below scores about
   80, and 20% below scores about 95.
2. **Recentering**: each fetch's median listing is treated as fairly priced,
   so scores follow today's market as the benchmarks age.
3. **Peer percentile** (35% of the score): where the listing's ₪/m² ranks
   among the other listings in the same search and city.

Rent listings get a peers-only "deal score", because the benchmarks are for
sale prices. Land, buildings and parking spots aren't scored. The benchmarks
are a mid-2025 snapshot; refresh `NEIGHBORHOOD_PPM` every few months (sources
are in the module docstring).

## Reports

`src/report.py` re-scans the whole market slice on each run, so it's a
snapshot rather than new-listing alerts. Reports are defined in `REPORTS`:

| Key | Contents |
|-----|----------|
| `standard` | Top 10: Tel Aviv buy ≤ ₪5.5M, 4 rooms, 2+ parking, ממ"ד, balcony |
| `premium` | Top 5: penthouse/roof or private house, Tel Aviv, ≤ ₪5.5M |
| `modiin-premium` | Top 5: penthouse or private house, Modi'in, ≤ ₪5M |
| `premium-rent`, `modiin-premium-rent` | Rent versions (≤ ₪12k), on demand only |

The Tel Aviv reports cover the center and north only. South Tel Aviv and Jaffa
are excluded with `SOUTH_HOODS` plus a latitude cutoff.

## Yad2 anti-bot notes

Yad2 is protected by **Radware Bot Manager**, which shows a "Verifying your
browser" challenge through `validate.perfdrive.com`. Test results:

| Approach | Result |
|----------|--------|
| Plain HTTP requests | ❌ blocked immediately |
| Headless browser (Playwright or Patchright) | ❌ detected, never loads |
| **Patchright + installed Chrome, visible window** | ✅ passes |

That's why `config.yaml` sets:

```yaml
fetcher: playwright
browser:
  headless: false   # a visible window is required
  channel: chrome   # your installed Google Chrome
```

[Patchright](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright) is a patched
Playwright that removes the automation signals Radware detects. The browser
profile in `.browser_profile/` keeps the clearance cookie between runs.

To stay unblocked, check no more often than every 5 minutes, keep
`headless: false`, and run from a residential Israeli connection.

Environment overrides: `YAD2_HEADLESS` (`0` or `1`), `YAD2_CHANNEL` (`chrome`
or `msedge`), `YAD2_PROFILE_DIR`.

If parsing suddenly returns 0 listings, Yad2 probably changed its page data.
The listing fields are read in `Listing.from_raw` in `src/yad2.py`, and the
scripts in `tests/` dump raw page data for comparison.

## Known limitations

- Each fetch returns at most about 200 listings for the map area. In a busy
  area, a new listing outside that set can be missed.
- Price history only covers listings and changes since price tracking was
  added. Yad2 doesn't publish price history.
- Offering this as a paid service would need a paid WhatsApp Business sender,
  hosting with a residential Israeli IP, a payment provider, and a check of
  Yad2's terms of use regarding commercial use of their data.

## Project layout

| Path | Purpose |
|------|---------|
| `config.yaml` | Searches, polling and browser settings |
| `.env` | Credentials (never commit; start from `.env.example`) |
| `src/bot.py` | Command-line entry point and alert loop |
| `src/trigger.py` | Telegram command listener |
| `src/chat.py`, `src/commands.py` | Chat mode and its text commands |
| `src/report.py`, `src/scoring.py` | Reports and bargain score |
| `src/yad2_playwright.py`, `src/yad2.py` | Browser fetching and listing parsing |
| `src/location.py` | City and neighborhood names to Yad2 ids (cached) |
| `src/notifier.py`, `src/telegram.py` | WhatsApp, Telegram and message routing |
| `src/store.py`, `src/subscribers.py`, `src/prices.py` | SQLite: seen listings, subscribers, price history |
| `run-*.bat` | Windows launchers |
| `tests/` | Unit tests and debugging probes |
