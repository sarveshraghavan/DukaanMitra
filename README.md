# DukaanMitra

**A voice-first ledger for small shops, in Tamil and Tanglish.**

Kirana shop owners still track sales, expenses and customer credit (*kadan*) in notebooks. DukaanMitra lets them say it instead:

> "Ravi 500 rupees ku goods vanginaru, 200 kudutharu"

The app shows the words it heard, reads back the bill (total, paid, due), and saves only after the shopkeeper says **"Aama"** or taps confirm. **"Illa"** cancels, and a spoken correction such as *"illa 600"* fixes a wrong amount. After saving, it speaks the customer's new balance and refreshes the ledger. Overdue customers can be reminded on WhatsApp with one tap.

Built for the Build for Bharat hackathon. Theme: Livelihoods and small business.

**Live demo:** https://dukaanmitra.onrender.com (free hosting: the first load can take about a minute, and entries are not saved permanently, see [Live demo](#live-demo)).

---

## Quick start (local, with Docker)

You need [Docker](https://docs.docker.com/get-docker/) with Compose. No API keys or `.env` file are required.

```bash
git clone https://github.com/sarveshraghavan/DukaanMitra.git
cd DukaanMitra
docker compose up --build
```

Open **http://localhost:3000** in **Chrome** (needed for the microphone).

### Demo accounts

Demo shops and a week of sample entries load on a fresh database when `SEED_DEMO=1`. Local Docker Compose defaults to `SEED_DEMO=0`; Render sets it to `1` for the hosted demo.

| Shop | Username | Password | Role |
|---|---|---|---|
| Selvam Stores | `selvam` | `demo123` | Owner |
| Selvam Stores | `kavi` | `demo123` | Cashier |
| Lakshmi Provision | `lakshmi` | `demo123` | Owner (a second shop, to show data isolation) |

You can also use **"Pudhu kadai register"** on the sign-in screen to create your own shop.

Seeding only runs on an empty database. To reset, run `docker compose down -v` and start again. Change or remove the demo accounts before any real use.

---

## Try this (the 60-second demo)

1. Sign in as `kavi` (cashier).
2. Tap the mic (or type) and say: **Ravi 500 rupees ku goods vanginaru, 200 kudutharu**.
3. Check the card: customer, total, paid, due from this bill, and total balance after saving.
4. Say **"Aama"**. It saves, speaks the new balance and refreshes the ledger.
5. Try a correction: repeat step 2, then say **"illa 600"**. The card updates.
6. Ask **"Ravi innum evlo kadan?"** for a spoken balance.
7. Say **"Ravi ku reminder anuppu"** to open a ready Tamil WhatsApp message (see [WhatsApp reminders](#whatsapp-reminders)).
8. Sign in as `selvam` (owner) to see CSV export, the activity log, undo/edit and the shop WhatsApp number.

More phrases:

| Say | What happens |
|---|---|
| `Muthu 100 kudutharu` | Records a payment |
| `Kumar ku 2 kilo arisi 120, 1 packet oil 150, 50 kudutharu` | A multi-item bill |
| `Ravee innum evlo kadan` | Fuzzy name match to "Ravi" |
| `Ravi number 9000000001` | Saves Ravi's WhatsApp number (after Aama) |
| `current bill 800 selavu` | An expense (owner only) |
| `Ravi 200 illa 300` | Corrects a saved entry (owner only) |
| `last entry cancel pannu` | Undo (owner only) |
| `innaiku summary` | Spoken daily totals |

---

## Features

- **Voice or typed entry** in Tamil, Tanglish and English
- **Confirm before save:** heard text, total, paid, due, and total balance, with *Aama* / *Illa*
- **Voice correction** of amounts before saving
- **Spoken replies:** new balance, daily summary
- **Tamil number words and digits** (for example *ainooru*, ஐநூறு, ௫௦௦)
- **Multi-item bills** and **fuzzy customer names**
- **Shops and staff:** every shop has its own private ledger; owners and cashiers sign in with different permissions
- **WhatsApp reminders** to a customer's saved number, with the balance, the shop name and the owner's contact
- **CSV export** and an **activity log** for owners
- **Works without any API key**

## Real shop snapshot

An exported grocery sales CSV from a shop contained **53 sales rows**. The rows recorded **₹4,234 collected** and **₹339 on credit**, for **₹4,573 total sales** (about **₹86 per row**). That is **92.6% collected** and **7.4% recorded as credit**.

These figures are calculated from the CSV's `Paid` and `Loan` columns; total sales is their sum. Customer names are omitted here. The CSV has no dates, so these are totals for the supplied file, not a daily or monthly result.

## Roles

| Action | Cashier | Owner |
|---|---|---|
| Record sales and payments | Yes | Yes |
| Ask balances, daily summary, send reminders | Yes | Yes |
| Add or change a customer's WhatsApp number | Yes | Yes |
| Change the shop's WhatsApp number | No | Yes |
| Record expenses, edit or undo entries | No | Yes |
| Export CSV, view activity log, add cashiers | No | Yes |

---

## WhatsApp reminders

DukaanMitra does **not** use the WhatsApp API and never sends messages by itself. It prepares a message, opens WhatsApp, and the shopkeeper taps **Send**.

- **Customer numbers:** add by voice ("Ravi number 9000000001", then *Aama*) or from the edit control in the Kadan list. Numbers are checked as Indian mobile numbers (10 digits starting with 6 to 9) and stored as `91XXXXXXXXXX`.
- **Shop number:** the owner can set the shop's WhatsApp number. It is added to reminders so the customer knows who to contact.
- **The reminder:** "Ravi ku reminder anuppu" or the WhatsApp button in the Kadan list opens `wa.me/<customer number>` with a Tamil message containing the balance, the shop name and the owner's number. If the customer has no number saved, WhatsApp opens with the message and the shopkeeper picks the contact.
- **Privacy:** numbers belong to one shop and are never visible to another. They are shown masked (for example `90000 xxxxx`) and are not written in full to the activity log.

---

## Live demo

**https://dukaanmitra.onrender.com** runs on Render's free plan, built from this repo.

- **Open and sign in:** visit the link and wait for the service to wake if needed. When `/api/health` shows `"demo": true`, use `selvam` / `demo123` (owner) or `kavi` / `demo123` (cashier). `lakshmi` / `demo123` opens a separate demo shop.
- **If demo sign-in is unavailable:** check `/api/health`. If it shows `"demo": false`, open the Render service's **Environment** settings, set `SEED_DEMO=1`, save, and redeploy. Demo accounts are created only when the database has no shops or entries. If you already registered a shop, use that account instead; seeding won't overwrite existing shop data.
- **Try the voice ledger:** sign in, type or speak `Ravi 500 rupees ku goods vanginaru, 200 kudutharu`, check for ₹500 total / ₹200 paid / ₹300 due, then confirm with **Aama**. For a reminder, ask `Ravi ku reminder anuppu`; WhatsApp opens a prefilled message for you to review and send.
- **Slow first load:** free services sleep after 15 minutes without traffic and can take about a minute to wake. A monitor pings `/api/health` every 10 minutes to reduce this.
- **Data is temporary:** the free plan's filesystem is ephemeral, so SQLite data can be lost when the service sleeps, restarts or redeploys. Demo accounts are seeded again on startup only if the database is empty and `SEED_DEMO=1`.
- **Demo only:** do not enter real shop records or real phone numbers on the hosted copy.

### Deploy your own copy on Render

1. Push this repo to GitHub.
2. On render.com choose **New, then Blueprint**, select the repo and the `main` branch, and deploy. `render.yaml` defines one free Docker web service with `/api/health` as the health check and `SEED_DEMO=1`.
3. Optionally set `GEMINI_API_KEY` under the service's **Environment** settings. Keep it as a secret; leave it unset to use the built-in parser.
4. Open the service URL and check `/api/health`. Confirm `"ok": true`; `"llm": true` means Gemini is configured, and `"demo": true` means demo seeding is enabled. Sign in with the demo accounts above if available, or register a shop on the sign-in screen.
5. Optionally add a free uptime monitor (for example UptimeRobot) for `/api/health` every 10 minutes.

The container listens on `$PORT` (Render sets it) and falls back to `3000` locally.

---

## How it works

```mermaid
flowchart LR
    subgraph Browser[Shopkeeper browser]
        Mic[Mic input]
        STT[Browser speech recognition\nTamil / Tanglish]
        Typed[Typed entry]
        Text[Recognized or typed text]
        UI[Confirm card\nAama / Illa]
        Voice[Spoken replies]
        WhatsApp[WhatsApp reminder link]
        Mic --> STT --> Text
        Typed --> Text
    end

    subgraph Server[FastAPI]
        Auth[Cookie sign-in\nOwner / cashier roles]
        Parse[Parse endpoint]
        Choose{Gemini configured\nand responds?}
        Gemini[Optional Gemini parser]
        Rules[Offline Tamil / Tanglish\nrule parser]
        Preview[Return draft and spoken confirmation]
        Commit[Commit confirmed entry]
        LedgerAPI[Ledger, summary\nand CSV endpoints]
        Reminder[Build prefilled Tamil\nreminder message]
        Auth --> Parse
        Parse --> Choose
        Choose -->|Yes| Gemini
        Choose -->|No or error| Rules
        Gemini --> Preview
        Rules --> Preview
        UI -->|Aama| Commit
        UI -->|Illa: cancel draft| Cancel[Cancel without saving]
        Commit --> LedgerAPI
        LedgerAPI --> Voice
        Parse -->|Reminder intent| Reminder
    end

    DB[(SQLite\nshop-scoped data)]
    WaMe[wa.me chat\nshopkeeper taps Send]
    Text -->|text over HTTPS| Auth
    Preview --> UI
    Commit --> DB
    LedgerAPI <--> DB
    Reminder --> WhatsApp --> WaMe
```

- Voice input and spoken replies use the **browser's speech recognition and synthesis** (`ta-IN` / `en-IN`). The server only receives text.
- Sentences are parsed by **Gemini** when `GEMINI_API_KEY` is set. If there is no key, or the call fails, the **built-in rule parser** takes over automatically.
- Nothing is saved until the user confirms.
- Every query and write is scoped to the signed-in user's shop.

## Configuration

All settings are optional. Copy `.env.example` to `.env` to change them.

| Variable | Purpose | Default |
|---|---|---|
| `GEMINI_API_KEY` | Enables Gemini parsing | unset (rule parser is used) |
| `GEMINI_MODEL` | Gemini model name | `gemini-2.5-flash` |
| `SEED_DEMO` | `1` loads demo shops and data on an empty database; `0` turns it off | `0` locally; `1` on Render |
| `DEMO_OWNER_PHONE` | Optional WhatsApp number for the demo shop, used when seeding | blank |
| `DEMO_CUSTOMER_PHONE` | Optional WhatsApp number for the demo customer "Ravi", used when seeding | blank |
| `DB_PATH` | SQLite file location | `/data/ledger.db` (a Docker volume) |
| `PORT` | Port the app listens on | `3000` (Render sets its own) |

Phone numbers are personal data: keep them only in your local, git-ignored `.env`, never in code, tests or the hosted copy. Never commit a real key.

## Tests

```bash
pip install -r requirements.txt
python tests.py     # parser, auth, roles, shop isolation, phones, CSV
python smoke.py     # API smoke test against a running server
```

## Project layout

```
main.py            FastAPI app: sign-in, roles, parse, preview, commit, ledger, export, phones
ledger.py          SQLite access; every function is scoped by shop_id
parser.py          Offline Tamil/Tanglish rule parser
prompt.py          System prompt for the Gemini parser
ledger.py          SQLite access, demo seeding and shop-scoped data
static/index.html  The single-page UI
tests.py, smoke.py Automated checks
Dockerfile, docker-compose.yml, render.yaml, .env.example
```

## Security notes

- Passwords are salted and hashed; sessions use an HttpOnly cookie.
- Customer names, phone numbers and spoken text are rendered as plain text, never as HTML.
- Owner-only actions are enforced on the server, not only hidden in the UI.
- Not built yet: login attempt limits, password reset.

## Known limitations

- Speech accuracy varies in noisy shops and with mixed Tamil-English speech. Chrome's Tamil recognition may return Tamil script, which will not match names saved in English letters, so the **Tanglish / English** setting with English-letter names is the most reliable path today.
- Microphone behaviour has not been tested on every phone and browser. Typed input always works.
- Time savings for shopkeepers are a target and have not yet been measured in pilots.
- The free hosted demo does not keep data permanently. No offline mode yet.

## Roadmap

End-of-day spoken totals, supplier dues, stock and low-stock reminders, offline use, persistent hosting, more Indian languages, and an optional dedicated Indian-language speech API for better accuracy.

---

Built by **Sarvesh Raghavan**.
