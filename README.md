# DukaanMitra
Voice-first ledger for kirana shops (Tamil/Tanglish). Run: `docker compose up --build`, open http://localhost:3000 (Chrome for the mic).
Works with no keys (rule-based parser). Set GEMINI_API_KEY in `.env` for LLM parsing.
Try: "Ravi 500 rupees ku goods vanginaru, 200 kudutharu" → "aama" → "Ravi innum evlo kadan?"

Features: voice ledger, multi-item bills ("Kumar ku 2 kilo arisi 120, 1 packet oil 150, 50 kudutharu"), Tamil number words,
fuzzy customer names, undo / edit ("Ravi 200 illa 300"), WhatsApp reminders, spoken daily summary, CSV export.
Tests: `python tests.py` (no server or keys needed).
