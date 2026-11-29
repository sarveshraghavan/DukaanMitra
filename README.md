# DukaanMitra

**A voice-first ledger for small shops, in Tamil and Tanglish.**

Kirana shop owners still track sales, expenses and customer credit (*kadan*) in notebooks. DukaanMitra lets them say it instead:

> "Ravi 500 rupees ku goods vanginaru, 200 kudutharu"

The app shows the words it heard, reads back the bill (total, paid, due), and saves only after the shopkeeper says **"Aama"** or taps confirm. **"Illa"** cancels, and a spoken correction such as *"illa 600"* fixes a wrong amount. After saving, it speaks the customer's new balance and refreshes the ledger.

Built for the Build for Bharat hackathon. Theme: Livelihoods and small business.

---

## Quick start

You need [Docker](https://docs.docker.com/get-docker/) with Compose. No API keys are required.

```bash
git clone https://github.com/sarveshraghavan/DukaanMitra.git
cd DukaanMitra
docker compose up --build
```

Open **http://localhost:3000** in **Chrome** (needed for the microphone).

## Live demo

**URL:** [https://dukaanmitra.onrender.com](https://dukaanmitra.onrender.com)

Demo logins:

| Username | Password | Role |
|---|---|---|
| `selvam` | `demo123` | Owner |
| `kavi` | `demo123` | Cashier |

The first load on Render's Free plan can take about a minute after the service wakes. The service sleeps after 15 minutes without inbound traffic, and its filesystem is ephemeral: ledger entries can be lost when it sleeps, restarts, or redeploys. This hosted copy is for demos only; **do not enter real shop data**.

### Demo accounts

Demo shops and a week of sample entries load when `SEED_DEMO=1`:

```bash
# macOS / Linux
SEED_DEMO=1 docker compose up --build

# Windows PowerShell
$env:SEED_DEMO=1; docker compose up --build
```

| Shop | Username | Password | Role |
|---|---|---|---|
| Selvam Stores | `selvam` | `demo123` | Owner |
| Selvam Stores | `kavi` | `demo123` | Cashier |
| Lakshmi Provision | `lakshmi` | `demo123` | Owner (a second shop, to show data isolation) |

Without demo data, use **"Pudhu kadai register"** on the sign-in screen to create your own shop.

Demo seeding only runs on an empty database. To reset, run `docker compose down -v`, then start again. Change or remove the demo accounts before any real use.

---

## Try this (the 60-second demo)

1. Sign in as `kavi` (cashier).
2. Tap the mic (or type) and say: **Ravi 500 rupees ku goods vanginaru, 200 kudutharu**.
3. Check the card: customer, total, paid, due from this bill, and total balance after saving.
4. Say **"Aama"**. It saves, speaks the new balance and refreshes the ledger.
5. Try a correction: repeat step 2, then say **"illa 600"**. The card updates.
6. Ask **"Ravi innum evlo kadan?"** for a spoken balance.
7. Say **"Ravi ku reminder anuppu"** to open a ready Tamil WhatsApp message.
8. Sign in as `selvam` (owner) to see CSV export, the activity log and undo/edit.

More phrases:

| Say | What happens |
|---|---|
| `Muthu 100 kudutharu` | Records a payment |
| `Kumar ku 2 kilo arisi 120, 1 packet oil 150, 50 kudutharu` | A multi-item bill |
| `Ravee innum evlo kadan` | Fuzzy name match to "Ravi" |
| `current bill 800 selavu` | An expense (owner only) |
| `Ravi 200 illa 300` | Corrects a saved entry (owner only) |
| `last entry cancel pannu` | Undo (owner only) |
| `innaiku summary` | Spoken daily totals |

## Features

- **Voice or typed entry** in Tamil, Tanglish and English
- **Confirm before save:** heard text, total, paid, due, and total balance, with *Aama* / *Illa*
- **Voice correction** of amounts before saving
- **Spoken replies:** new balance, daily summary
- **Tamil number words and digits** (for example *ainooru*, ஐநூறு, ௫௦௦)
- **Multi-item bills** and **fuzzy customer names**
- **Shops and staff:** every shop has its own private ledger; owners and cashiers sign in with different permissions
- **WhatsApp reminders:** opens a ready Tamil message; the shopkeeper picks the contact and sends
- **WhatsApp numbers:** save a customer's number after voice confirmation or from the Kadan list; owners can set the shop number for customer replies
- **CSV export** and an **activity log** for owners
- **Works without any API key**

## Roles

| Action | Cashier | Owner |
|---|---|---|
| Record sales and payments | Yes | Yes |
| Ask balances, daily summary, send reminders | Yes | Yes |
| Record expenses, edit or undo entries | No | Yes |
| Export CSV, view activity log, add cashiers | No | Yes |

---

## How it works

```
Browser (Chrome)  --text-->  FastAPI backend  -->  SQLite (ledger per shop, activity log)
mic, typed box,              sign-in, roles,
confirm card,                shop-scoped queries
spoken replies               |
                             +--> Parser: Gemini (optional) -> built-in rule parser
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
| `SEED_DEMO` | `1` loads demo shops and data on an empty database | `0` |
| `DB_PATH` | SQLite file location | `/data/ledger.db` (a Docker volume) |
| `DEMO_OWNER_PHONE` | Optional demo owner WhatsApp number (local `.env` only) | blank |
| `DEMO_CUSTOMER_PHONE` | Optional demo Ravi WhatsApp number (local `.env` only) | blank |

Never commit a real key. `.env` is git-ignored.
Use valid Indian mobile numbers only in your private `.env`; `.env.example` intentionally contains blank phone placeholders.

## Tests

```bash
pip install -r requirements.txt
python tests.py     # parser, auth, roles, shop isolation, CSV
python smoke.py     # API smoke test against a running server
```

## Project layout

```
main.py            FastAPI app: sign-in, roles, parse, preview, commit, ledger, export
ledger.py          SQLite access; every function is scoped by shop_id
parser.py          Offline Tamil/Tanglish rule parser
prompt.py          System prompt for the Gemini parser
static/index.html  The single-page UI
tests.py, smoke.py Automated checks
Dockerfile, docker-compose.yml, .env.example
```

## Security notes

- Passwords are salted and hashed; sessions use an HttpOnly cookie.
- Customer names and spoken text are rendered as plain text, never as HTML.
- Owner-only actions are enforced on the server, not only hidden in the UI.
- Not built yet: login attempt limits, password reset.

## Known limitations

- Speech accuracy varies in noisy shops and with mixed Tamil-English speech. Chrome's Tamil recognition may return Tamil script, which will not match names saved in English letters, so the **Tanglish / English** setting with English-letter names is the most reliable path today.
- Microphone behaviour has not been tested on every phone and browser. Typed input always works.
- Time savings for shopkeepers are a target and have not yet been measured in pilots.
- No offline mode yet.

## Roadmap

End-of-day spoken totals, supplier dues, stock and low-stock reminders, offline use, more Indian languages, and an optional dedicated Indian-language speech API for better accuracy.

---

Built by **Sarvesh Raghavan**.
