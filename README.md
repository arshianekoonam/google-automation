# Google Automation — Academic & Immigration Gmail Monitor

<p align="center">
  <img src="assets/bot_profile.jpg" alt="Academic Mail Alert Avatar" width="140" />
</p>

An automated **Gmail-to-Telegram real-time monitor** built specifically for graduate university applicants and visa/residence-permit tracking (`Finland / Migri`, `Norway / UDI`, `Italy / Universitaly & VFS`, `Sweden`, `Germany`, `IELTS / ETS`, faculty & scholarship correspondence).

---

## Key Features

- **Dual Gmail Backends + Zero-Server Option**
  - **Gmail IMAP (`App Password`)**: Reliable 24/7 operation without OAuth 7-day token expiration.
  - **Official Gmail REST API (`OAuth2`, `gmail.readonly`)**: Direct REST polling with thread deep-links and automatic token refresh.
  - **Serverless Google Apps Script (`apps_script/Code.gs`)**: Zero-server fallback running inside your own Google Account on a 5-minute trigger.
- **Smart Academic & Visa Priority Scoring (`src/classifier.py`)**
  - Ranks messages into `CRITICAL`, `HIGH`, `NORMAL`, and `IGNORE` tiers.
  - Pre-configured for **Migri / Enter Finland**, **UDI / Søknadsweb**, **Universitaly / Polimi / Polito / Sapienza / UniBo / UniPd**, **NTNU / UiO / UiB**, **Aalto / Helsinki / LUT**, **KTH / Chalmers**, **VFS Global**, **IDP / British Council / ETS**.
  - Filters out promotional webinars and newsletters (`CATEGORY_PROMOTIONS`) unless personal admission or decision phrases appear.
- **SQLite Deduplication & Dynamic Rules (`src/storage.py`)**
  - Stores processed `Message-ID`s so you never get duplicate alerts—and never miss emails already opened on your phone.
  - Supports adding/removing custom watched domains, keywords, or ignore patterns directly from Telegram.
- **Owner-Locked Interactive Telegram Bot (`aiogram 3`)**
  - Rich HTML cards with country badge, priority score, extracted action hints, attachments count, snippet preview, and direct **Open in Gmail** link.

---

## Architecture

```
Gmail Inbox (IMAP SSL / Gmail API OAuth2)
        │
        ▼
  MonitorEngine ──▶ EmailClassifier (Domains + Decision Phrases + Anti-Noise + SQLite Rules)
        │
        ├──▶ SQLite Store (Deduplication, History, Custom Rules)
        └──▶ aiogram 3 Bot ──▶ Owner Telegram Chat (/status, /check, /recent, /rules)
```

---

## Quick Start

### 1. Clone & Install

```bash
git clone https://github.com/YOUR_USERNAME/google-automation.git
cd google-automation
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

### 2. Configure Telegram in `.env`

1. Create a bot with `@BotFather` and paste `TELEGRAM_BOT_TOKEN`.
2. Set `TELEGRAM_OWNER_ID` to your numeric Telegram user ID (restricts all commands to you alone).
3. Set `GMAIL_ADDRESS` to your academic email.

### 3. Connect Gmail (Pick One Method)

- **Option A — Gmail App Password (Recommended for 24/7):**
  1. Enable 2-Step Verification on your Google Account.
  2. Create a 16-character App Password at `myaccount.google.com/apppasswords`.
  3. Paste it into `GMAIL_APP_PASSWORD=` in `.env`.

- **Option B — Official Gmail API (OAuth2):**
  1. Create a Desktop OAuth2 client in Google Cloud Console (enable Gmail API) and download `credentials.json` to the project root.
  2. Run the one-time consent flow:
     ```bash
     python -m src.main --auth-gmail
     ```

- **Option C — Zero-Server Google Apps Script:**
  Deploy `apps_script/Code.gs` inside `script.google.com` with `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` script properties.

### 4. Run

```bash
# Continuous bot + background polling
python -m src.main

# Single cron-style check
python -m src.main --once

# Docker Compose
docker compose up -d --build
```

Windows 24/7 Scheduled Task scripts are included under `scripts/` (`install_service.ps1`, `start_service.ps1`, `status_service.ps1`, `stop_service.ps1`).

---

## Telegram Commands

| Command | Description |
| :--- | :--- |
| `/start` / `/status` | View active backend, target email, last poll time, and counters |
| `/check` | Immediately poll the mailbox right now |
| `/recent` | Show the last 10 tracked academic/immigration alerts |
| `/rules` | List built-in coverage and custom SQLite rules |
| `/add_rule domain kth.se` | Add a custom domain, keyword, or ignore rule |
| `/del_rule 1` | Delete a custom rule by ID or pattern |
| `/test_alert` | Preview sample Migri Finland and university admission cards |

---

## Running Tests

```bash
pytest -v
```
