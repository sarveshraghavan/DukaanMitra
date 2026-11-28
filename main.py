"""DukaanMitra API: voice text -> Gemini (optional) or rules -> confirm -> ledger."""
import os, json
from typing import Literal
from urllib.parse import quote
import httpx
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import ledger as L
from parser import rule_parse
from prompt import SYSTEM_PROMPT

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
SHOP = os.getenv("SHOP_NAME", "DukaanMitra")
WISPR_URL = "https://platform-api.wisprflow.ai/api/v1/dash/api"
WISPR_MAX_AUDIO_CHARS = 25 * 1024 * 1024
INTENTS = {"sale", "payment", "expense", "query", "summary", "remind", "undo", "edit", "unknown"}
app = FastAPI(title="DukaanMitra")

class Text(BaseModel):
    text: str

class Draft(BaseModel):
    intent: str
    customer: str | None = None
    total: float = 0
    paid: float = 0
    note: str = ""
    old: float = 0
    new: float = 0

class Transcription(BaseModel):
    audio: str
    lang: Literal["ta", "en"]

async def wispr_call(key, payload):
    async with httpx.AsyncClient(timeout=15) as h:
        return await h.post(WISPR_URL, headers={"Authorization": f"Bearer {key}"}, json=payload)

@app.post("/api/transcribe")
async def transcribe(body: Transcription):
    if len(body.audio) > WISPR_MAX_AUDIO_CHARS:
        return dict(ok=False, reason="too_large")
    key = os.getenv("WISPR_API_KEY")
    if not key:
        return dict(ok=False, reason="key_not_set")
    c = L.db()
    try:
        names = [r[0] for r in c.execute(
            "SELECT DISTINCT customer FROM txns WHERE customer IS NOT NULL ORDER BY customer LIMIT 100")]
    finally:
        c.close()
    payload = {"audio": body.audio, "language": [body.lang],
               "context": {"dictionary_context": names}}
    try:
        response = await wispr_call(key, payload)
    except httpx.TimeoutException:
        return dict(ok=False, reason="timeout")
    except httpx.HTTPError:
        return dict(ok=False, reason="network_error")
    if response.status_code != 200:
        return dict(ok=False, reason=f"upstream_http_{response.status_code}")
    try:
        result = response.json()
        text = str(result.get("text") or "").strip()
    except (ValueError, AttributeError):
        return dict(ok=False, reason="invalid_response")
    if not text:
        return dict(ok=False, reason="empty_text")
    return dict(ok=True, text=text, detected_language=result.get("detected_language"))

async def llm_parse(text):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=8) as h:
            r = await h.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
                headers={"x-goog-api-key": key},
                json={"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                      "contents": [{"parts": [{"text": text}]}],
                      "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
        p = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        return p if p.get("intent") in INTENTS else None
    except Exception:
        return None  # offline / bad key / quota: rule parser takes over

def describe(r):
    return f"{r['customer'] or 'shop'} {r['kind']} {L.n(r['total'] or r['paid'])}"

def reply_for(d, items):
    old = L.balance(d.customer) if d.customer else 0
    if d.intent == "sale":
        bill = f" ({len(items)} items)" if items else ""
        return (f"{d.customer} ku {L.n(d.total)} rupees goods{bill}, {L.n(d.paid)} kudutharu, "
                f"balance {L.n(old + d.total - d.paid)}. Save pannalaama?")
    if d.intent == "payment":
        return f"{d.customer} kitta {L.n(d.paid)} rupees vandhuchu. Pudhu balance {L.n(old - d.paid)}. Save pannalaama?"
    return f"Selavu {L.n(d.total)} rupees. Save pannalaama?"

@app.post("/api/parse")
async def parse(body: Text):
    p = await llm_parse(body.text) or rule_parse(body.text)
    it, name, fuzzy = p.get("intent"), p.get("customer"), ""
    unclear = dict(intent="unknown", say="Puriyala. Thirumba sollunga, example: Ravi 500 goods, 200 kudutharu.")
    if it == "summary":
        s = L.summary()
        return dict(intent=it, say=f"Innaiku sales {s['sales']}, vasool {s['collected']}, selavu "
                    f"{s['expenses']}. Mothama kadan baaki {s['outstanding']} rupees.")
    if it == "undo":
        r = L.last()
        if not r:
            return dict(intent=it, say="Cancel panna entry illa.")
        d = Draft(intent="undo", note=describe(r))
        return dict(intent=it, draft=d.model_dump(), say=f"Kadaisi entry, {d.note}, cancel pannalaama?")
    if it in ("sale", "payment", "query", "remind", "edit") and not name:
        return unclear
    if name:
        orig = name
        name, amb = L.resolve(name)
        if amb:
            return dict(intent="clarify", say=" ah illa ".join(amb) + "? Yaar? Peyar sollunga.")
        fuzzy = f"({orig} ah {name} nu eduthukitten) " if name.lower() != orig.lower() else ""
    if it == "query":
        return dict(intent=it, say=f"{fuzzy}{name} innum {L.balance(name)} rupees kadan vachirukaaru.")
    if it == "remind":
        bal = L.balance(name)
        if bal <= 0:
            return dict(intent=it, say=f"{name} ku kadan illa.")
        msg = f"வணக்கம் {name}, உங்கள் பாக்கி ₹{bal}. வசதிப்படி செலுத்தவும். நன்றி - {SHOP}"
        return dict(intent=it, link="https://wa.me/?text=" + quote(msg), message=msg,
                    say=f"{name} ku {bal} rupees reminder ready. WhatsApp la anuppunga.")
    if it == "edit":
        old, new = float(p.get("old") or 0), float(p.get("new") or 0)
        if not (old and new and L.edit_target(name, old)):
            return dict(intent="unknown", say=f"{name} oda kadaisi entry la {L.n(old)} illa.")
        d = Draft(intent="edit", customer=name, old=old, new=new)
        return dict(intent=it, draft=d.model_dump(), say=f"{name} entry {L.n(old)} ah {L.n(new)} ku maathalaama?")
    items = p.get("items") or []
    total, paid = float(p.get("total") or 0), float(p.get("paid") or 0)
    if it not in ("sale", "payment", "expense") or not (total or paid):
        return unclear
    note = "; ".join(f"{i.get('qty')} {i.get('unit')} {i.get('name')} ₹{i.get('price')}" for i in items) or body.text
    d = Draft(intent=it, customer=name if it != "expense" else None, total=total, paid=paid, note=note)
    return dict(intent=it, draft=d.model_dump(), say=fuzzy + reply_for(d, items))

@app.post("/api/commit")
def commit(d: Draft):
    if d.intent == "undo":
        L.undo()
        return dict(say="Cancel pannitten.")
    if d.intent == "edit":
        L.edit(d.customer, d.old, d.new)
    else:
        L.add(d.intent, d.customer, d.total, d.paid, d.note)
    if d.customer:
        return dict(say=f"Save aachu. {d.customer} balance {L.balance(d.customer)} rupees.")
    return dict(say="Selavu save aachu.")

@app.get("/api/ledger")
def ledger_view():
    cust = L.db().execute("SELECT customer, SUM(total-paid) bal FROM txns WHERE kind IN('sale','payment') "
                          "GROUP BY lower(customer) HAVING bal!=0 ORDER BY bal DESC").fetchall()
    recent = L.db().execute("SELECT * FROM txns ORDER BY id DESC LIMIT 8").fetchall()
    return dict(customers=[dict(r) for r in cust], recent=[dict(r) for r in recent], summary=L.summary())

@app.get("/api/export.csv")
def export():
    return PlainTextResponse(L.csv_text(), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=dukaanmitra.csv"})

@app.get("/api/health")
def health():
    return dict(ok=True, llm=bool(os.getenv("GEMINI_API_KEY")),
                wispr=bool(os.getenv("WISPR_API_KEY")))

app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True))
