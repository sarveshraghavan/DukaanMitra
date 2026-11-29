"""DukaanMitra API: cookie-authenticated, shop-scoped voice ledger."""
import json
import os
from typing import Literal
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import ledger as L
from parser import rule_parse
from prompt import SYSTEM_PROMPT

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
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


class Preview(BaseModel):
    text: str
    draft: Draft


class Credentials(BaseModel):
    username: str
    password: str


class Registration(Credentials):
    shop: str


class Cashier(Credentials):
    pass

class Transcription(BaseModel):
    audio: str
    lang: Literal["ta", "en"]


@app.on_event("startup")
def startup():
    L.initialize(seed_demo=os.getenv("SEED_DEMO", "0") == "1")


def current_user(request: Request):
    user = L.session_user(request.cookies.get("dm_session"))
    if not user:
        raise HTTPException(401, "Sign in required")
    return user


def owner(user):
    if user["role"] != "owner":
        raise HTTPException(403, "Owner access required")


def set_session(response, token):
    response.set_cookie("dm_session", token, max_age=L.SESSION_SECONDS, httponly=True,
                        samesite="lax", secure=os.getenv("COOKIE_SECURE", "0") == "1", path="/")


@app.post("/api/login")
def login(body: Credentials, response: Response):
    user = L.authenticate(body.username, body.password)
    if not user:
        raise HTTPException(401, "Username or password is incorrect")
    token = L.new_session(user["id"])
    set_session(response, token)
    return {"user": user}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    L.revoke_session(request.cookies.get("dm_session"))
    response.delete_cookie("dm_session", path="/")
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    return {"user": current_user(request)}


@app.post("/api/register")
def register(body: Registration, response: Response):
    if len(body.password) < 6 or not body.shop.strip() or not body.username.strip():
        raise HTTPException(400, "Shop, username and a 6 character password are required")
    try:
        L.create_shop(body.shop, body.username, body.password)
    except Exception as e:
        if "UNIQUE" in str(e):
            raise HTTPException(409, "That username is already taken")
        raise
    user = L.authenticate(body.username, body.password)
    set_session(response, L.new_session(user["id"]))
    return {"user": user}


@app.post("/api/add-cashier")
def add_cashier(body: Cashier, request: Request):
    user = current_user(request); owner(user)
    if len(body.password) < 6 or not body.username.strip():
        raise HTTPException(400, "Username and a 6 character password are required")
    try:
        L.add_user(user["shop_id"], body.username, body.password)
    except Exception as e:
        if "UNIQUE" in str(e):
            raise HTTPException(409, "That username is already taken")
        raise
    L.log_activity(user, "add_cashier", body.username)
    return {"ok": True}


@app.get("/api/activity")
def get_activity(request: Request):
    user = current_user(request); owner(user)
    return {"activity": L.activity(user["shop_id"])}


async def wispr_call(key, payload):
    async with httpx.AsyncClient(timeout=15) as h:
        return await h.post(WISPR_URL, headers={"Authorization": f"Bearer {key}"}, json=payload)


@app.post("/api/transcribe")
async def transcribe(body: Transcription, request: Request):
    user = current_user(request)
    if len(body.audio) > WISPR_MAX_AUDIO_CHARS:
        return {"ok": False, "reason": "too_large"}
    key = os.getenv("WISPR_API_KEY")
    if not key:
        return {"ok": False, "reason": "key_not_set"}
    c = L.db()
    try:
        names = [r[0] for r in c.execute("SELECT DISTINCT customer FROM txns WHERE shop_id=? AND customer IS NOT NULL ORDER BY customer LIMIT 100", (user["shop_id"],))]
    finally:
        c.close()
    try:
        response = await wispr_call(key, {"audio": body.audio, "language": [body.lang], "context": {"dictionary_context": names}})
    except httpx.TimeoutException:
        return {"ok": False, "reason": "timeout"}
    except httpx.HTTPError:
        return {"ok": False, "reason": "network_error"}
    if response.status_code != 200:
        return {"ok": False, "reason": f"upstream_http_{response.status_code}"}
    try:
        result = response.json(); text = str(result.get("text") or "").strip()
    except (ValueError, AttributeError):
        return {"ok": False, "reason": "invalid_response"}
    return {"ok": bool(text), "text": text, "detected_language": result.get("detected_language")} if text else {"ok": False, "reason": "empty_text"}


async def llm_parse(text):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=8) as h:
            r = await h.post(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
                headers={"x-goog-api-key": key}, json={"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"parts": [{"text": text}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
        p = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        return p if p.get("intent") in INTENTS else None
    except Exception:
        return None


def describe(row):
    return f"{row['customer'] or 'shop'} {row['kind']} {L.n(row['total'] or row['paid'])}"


def reply_for(draft, items, user):
    old = L.balance(draft.customer, user["shop_id"]) if draft.customer else 0
    if draft.intent == "sale":
        bill = f" ({len(items)} items)" if items else ""
        return f"{draft.customer} ku {L.n(draft.total)} rupees goods{bill}, {L.n(draft.paid)} kudutharu, balance {L.n(old + draft.total - draft.paid)}. Save pannalaama?"
    if draft.intent == "payment":
        return f"{draft.customer} kitta {L.n(draft.paid)} rupees vandhuchu. Pudhu balance {L.n(old - draft.paid)}. Save pannalaama?"
    return f"Selavu {L.n(draft.total)} rupees. Save pannalaama?"


def parse_correction(text, draft, user):
    import re
    nums = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]
    if not nums or draft.intent not in ("sale", "payment", "expense"):
        return None
    target = "total" if draft.intent in ("sale", "expense") else "paid"
    current = getattr(draft, target)
    lower = text.lower()
    if len(nums) >= 2 and nums[0] == current:
        replacement = nums[-1]
    elif len(nums) == 1 and ("illa" in lower or "not" in lower):
        replacement = nums[0]
    else:
        return None
    data = draft.model_dump(); data[target] = replacement
    updated = Draft(**data)
    balance_after = None
    if updated.customer:
        old_balance = L.balance(updated.customer, user["shop_id"])
        balance_after = L.n(old_balance + updated.total - updated.paid)
    return {"intent": updated.intent, "draft": updated.model_dump(), "say": reply_for(updated, [], user),
            "total": updated.total, "paid": updated.paid,
            "due": L.n(updated.total - updated.paid) if updated.intent == "sale" else 0,
            "balance_after": balance_after}


@app.post("/api/preview")
def preview(body: Preview, request: Request):
    user = current_user(request)
    result = parse_correction(body.text, body.draft, user)
    if not result:
        raise HTTPException(422, "Could not understand that correction")
    return result


@app.post("/api/parse")
async def parse(body: Text, request: Request):
    user = current_user(request)
    p = await llm_parse(body.text) or rule_parse(body.text)
    it, name, fuzzy = p.get("intent"), p.get("customer"), ""
    unclear = {"intent": "unknown", "say": "Puriyala. Thirumba sollunga, example: Ravi 500 goods, 200 kudutharu."}
    if it == "summary":
        s = L.summary(user["shop_id"])
        return {"intent": it, "say": f"Innaiku sales {s['sales']}, vasool {s['collected']}, selavu {s['expenses']}. Mothama kadan baaki {s['outstanding']} rupees.", "summary": s}
    if it == "undo":
        owner(user)
        row = L.last(shop_id=user["shop_id"])
        if not row: return {"intent": it, "say": "Cancel panna entry illa."}
        d = Draft(intent="undo", note=describe(row))
        return {"intent": it, "draft": d.model_dump(), "say": f"Kadaisi entry, {d.note}, cancel pannalaama?"}
    if it == "expense": owner(user)
    if it in ("sale", "payment", "query", "remind", "edit") and not name: return unclear
    if name:
        orig = name; name, amb = L.resolve(name, user["shop_id"])
        if amb: return {"intent": "clarify", "say": " ah illa ".join(amb) + "? Yaar? Peyar sollunga."}
        fuzzy = f"({orig} ah {name} nu eduthukitten) " if name.lower() != orig.lower() else ""
        if name.lower() == orig.lower() and not L.balance(name, user["shop_id"]) and orig.lower() not in [str(r[0]).lower() for r in L.db().execute("SELECT customer FROM txns WHERE shop_id=?", (user["shop_id"],))]:
            if it in ("query", "remind"): return {"intent": it, "say": f"{name} indha kadai customer list la illa."}
    if it == "query": return {"intent": it, "say": f"{fuzzy}{name} innum {L.balance(name, user['shop_id'])} rupees kadan vachirukaaru."}
    if it == "remind":
        bal = L.balance(name, user["shop_id"])
        if bal <= 0: return {"intent": it, "say": f"{name} ku kadan illa."}
        msg = f"வணக்கம் {name}, உங்கள் பாக்கி ₹{bal}. வசதிப்படி செலுத்தவும். நன்றி - {user['shop']}"
        return {"intent": it, "link": "https://wa.me/?text=" + quote(msg), "message": msg, "say": f"{name} ku {bal} rupees reminder ready. WhatsApp la anuppunga."}
    if it == "edit":
        owner(user)
        old, new = float(p.get("old") or 0), float(p.get("new") or 0)
        if not (old and new and L.edit_target(name, old, user["shop_id"])): return {"intent": "unknown", "say": f"{name} oda kadaisi entry la {L.n(old)} illa."}
        d = Draft(intent="edit", customer=name, old=old, new=new)
        return {"intent": it, "draft": d.model_dump(), "say": f"{name} entry {L.n(old)} ah {L.n(new)} ku maathalaama?"}
    items = p.get("items") or []; total, paid = float(p.get("total") or 0), float(p.get("paid") or 0)
    if it not in ("sale", "payment", "expense") or not (total or paid): return unclear
    note = "; ".join(f"{i.get('qty')} {i.get('unit')} {i.get('name')} ₹{i.get('price')}" for i in items) or body.text
    d = Draft(intent=it, customer=name if it != "expense" else None, total=total, paid=paid, note=note)
    due = L.n(total - paid)
    balance_after = None
    if name and it in ("sale", "payment"):
        old_balance = L.balance(name, user["shop_id"])
        balance_after = L.n(old_balance + total - paid)
    return {"intent": it, "draft": d.model_dump(), "say": fuzzy + reply_for(d, items, user),
            "total": L.n(total), "paid": L.n(paid), "due": due if it == "sale" else 0,
            "balance_after": balance_after}


@app.post("/api/commit")
def commit(d: Draft, request: Request):
    user = current_user(request)
    if d.intent in ("undo", "edit", "expense"): owner(user)
    if d.intent == "undo": L.undo(user["shop_id"])
    elif d.intent == "edit": L.edit(d.customer, d.old, d.new, user["shop_id"])
    else: L.add(d.intent, d.customer, d.total, d.paid, d.note, user["shop_id"], user["username"])
    L.log_activity(user, d.intent, f"{d.customer or ''} {d.total} {d.paid}")
    if d.customer: return {"say": f"Save aachu. {d.customer} balance {L.balance(d.customer, user['shop_id'])} rupees.", "balance": L.balance(d.customer, user["shop_id"])}
    return {"say": "Selavu save aachu."}


@app.get("/api/ledger")
def ledger_view(request: Request):
    user = current_user(request); shop_id = user["shop_id"]
    c = L.db()
    try:
        cust = c.execute("SELECT customer,SUM(total-paid) bal FROM txns WHERE shop_id=? AND kind IN('sale','payment') GROUP BY lower(customer) HAVING bal!=0 ORDER BY bal DESC", (shop_id,)).fetchall()
        recent = c.execute("SELECT id,ts,customer,kind,total,paid,note,created_by FROM txns WHERE shop_id=? ORDER BY id DESC LIMIT 8", (shop_id,)).fetchall()
    finally: c.close()
    return {"shop": user["shop"], "customers": [dict(r) for r in cust], "recent": [dict(r) for r in recent], "summary": L.summary(shop_id)}


@app.get("/api/export.csv")
def export(request: Request):
    user = current_user(request); owner(user)
    return PlainTextResponse(L.csv_text(user["shop_id"]), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=dukaanmitra.csv"})


@app.get("/api/health")
def health():
    return {"ok": True, "llm": bool(os.getenv("GEMINI_API_KEY")), "wispr": bool(os.getenv("WISPR_API_KEY")), "demo": os.getenv("SEED_DEMO", "0") == "1"}


app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True))
