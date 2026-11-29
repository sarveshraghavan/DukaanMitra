# DukaanMitra
Voice-first ledger for kirana shops (Tamil/Tanglish). Run: `docker compose up --build`, open http://localhost:3000 (Chrome for the mic).
Works with no keys (rule-based parser). Set GEMINI_API_KEY in `.env` for LLM parsing.
Try: "Ravi 500 rupees ku goods vanginaru, 200 kudutharu" → "aama" → "Ravi innum evlo kadan?"

### Voice input

With `WISPR_API_KEY` set in `.env`, the mic records 16 kHz WAV audio and sends it to Wispr Flow through the backend. Without a key, or if Wispr fails, the browser's SpeechRecognition is used automatically. The key is never sent to the browser.

Features: voice ledger, multi-item bills ("Kumar ku 2 kilo arisi 120, 1 packet oil 150, 50 kudutharu"), Tamil number words,
fuzzy customer names, undo / edit ("Ravi 200 illa 300"), WhatsApp reminders, spoken daily summary, CSV export.
Tests: `python tests.py` (no server or keys needed).


### Demo data and real shops

Fresh installs do not create demo users or seeded ledger rows. To opt into the demo account set `SEED_DEMO=1` before starting. Demo credentials are `selvam` / `demo123` (owner) and `kavi` / `demo123` (cashier); never use demo seeding for real shop data. Create a shop through the sign-in screen instead.

`SEED_DEMO=0` prevents demo seeding on a fresh database. It does not delete or change demo accounts already stored in the named Docker volume; preserve or migrate existing data deliberately before using that volume for a real shop.
