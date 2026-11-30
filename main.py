"""DukaanMitra API: cookie-authenticated, shop-scoped voice ledger."""
import json
import os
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
INTENTS = {"sale", "payment", "expense", "query", "summary", "remind", "undo", "edit", "set_phone", "unknown"}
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
    phone: str | None = None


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


class CustomerPhone(BaseModel):
    customer: str
    phone: str = ""


class ShopPhone(BaseModel):
    phone: str = ""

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
    rules = rule_parse(body.text)
    # Phone commands contain personal data; parse locally and never send them to Gemini.
    p = rules if rules.get("intent") == "set_phone" else await llm_parse(body.text) or rules
    # If the offline parser identifies both sides of a sale, keep its amount roles.
    # Gemini can still improve the customer/item wording, but must not turn the bill
    # total into money received (or vice versa).
    if rules.get("intent") == "sale" and rules.get("total") and rules.get("paid"):
        p = {**p, "intent": "sale", "total": rules["total"], "paid": rules["paid"]}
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
    if it in ("sale", "payment", "query", "remind", "edit", "set_phone") and not name: return unclear
    if name:
        orig = name; name, amb = L.resolve(name, user["shop_id"])
        if amb: return {"intent": "clarify", "say": " ah illa ".join(amb) + "? Yaar? Peyar sollunga."}
        fuzzy = f"({orig} ah {name} nu eduthukitten) " if name.lower() != orig.lower() else ""
        if name.lower() == orig.lower() and not L.balance(name, user["shop_id"]) and orig.lower() not in [str(r[0]).lower() for r in L.db().execute("SELECT customer FROM txns WHERE shop_id=?", (user["shop_id"],))]:
            if it in ("query", "remind"): return {"intent": it, "say": f"{name} indha kadai customer list la illa."}
    if it == "query": return {"intent": it, "say": f"{fuzzy}{name} innum {L.balance(name, user['shop_id'])} rupees kadan vachirukaaru."}
    if it == "set_phone":
        try:
            phone = L.normalize_phone(p.get("phone"))
        except ValueError as e:
            raise HTTPException(422, str(e))
        d = Draft(intent="set_phone", customer=name, phone=str(p.get("phone") or ""))
        return {"intent": it, "draft": d.model_dump(), "phone_masked": L.mask_phone(phone),
                "say": f"{name} oda WhatsApp number {L.mask_phone(phone)} ah save pannalaama?"}
    if it == "remind":
        bal = L.balance(name, user["shop_id"])
        if bal <= 0: return {"intent": it, "say": f"{name} ku kadan illa."}
        customer_phone = L.customer_phone(user["shop_id"], name)
        owner_phone = L.shop_phone(user["shop_id"])
        msg = reminder_message(name, bal, user["shop"], owner_phone)
        link = reminder_link(msg, customer_phone)
        say = (f"{name} oda number illa, add pannunga. {bal} rupees reminder ready. WhatsApp la anuppunga."
               if not customer_phone else f"{name} ku {bal} rupees reminder ready. WhatsApp la anuppunga.")
        return {"intent": it, "link": link, "message": msg, "say": say}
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
    if d.intent == "set_phone":
        if not d.customer or not d.phone:
            raise HTTPException(400, "Customer and phone number are required")
        try:
            phone = L.set_customer_phone(user["shop_id"], d.customer, d.phone)
        except ValueError as e:
            raise HTTPException(422, str(e))
        L.log_activity(user, "customer_phone_updated", d.customer)
        return {"say": f"{d.customer} oda number {L.mask_phone(phone)} save aachu."}
    if d.intent == "undo": L.undo(user["shop_id"])
    elif d.intent == "edit": L.edit(d.customer, d.old, d.new, user["shop_id"])
    else: L.add(d.intent, d.customer, d.total, d.paid, d.note, user["shop_id"], user["username"])
    L.log_activity(user, d.intent, f"{d.customer or ''} {d.total} {d.paid}")
    if d.customer: return {"say": f"Save aachu. {d.customer} balance {L.balance(d.customer, user['shop_id'])} rupees.", "balance": L.balance(d.customer, user["shop_id"])}
    return {"say": "Selavu save aachu."}


def reminder_message(customer, balance, shop_name, owner_phone=None):
    message = f"வணக்கம் {customer}, உங்கள் பாக்கி ₹{balance}. வசதிப்படி செலுத்தவும்."
    if owner_phone:
        message += f"\nகடை உரிமையாளரை +{owner_phone} என்ற எண்ணில் அழைக்கவும் அல்லது WhatsApp செய்தி அனுப்பவும்."
    return f"{message}\nநன்றி - {shop_name}"


def reminder_link(message, customer_phone=None):
    target = customer_phone or ""
    return "https://wa.me/" + target + "?text=" + quote(message)


@app.post("/api/customer-phone")
def update_customer_phone(body: CustomerPhone, request: Request):
    user = current_user(request)
    try:
        phone = L.set_customer_phone(user["shop_id"], body.customer, body.phone)
    except ValueError as e:
        raise HTTPException(422, str(e))
    L.log_activity(user, "customer_phone_updated", body.customer)
    return {"ok": True, "has_phone": bool(phone), "phone_masked": L.mask_phone(phone)}


@app.get("/api/shop-phone")
def get_shop_phone(request: Request):
    user = current_user(request); owner(user)
    phone = L.shop_phone(user["shop_id"])
    return {"has_phone": bool(phone), "phone_masked": L.mask_phone(phone)}


@app.post("/api/shop-phone")
def update_shop_phone(body: ShopPhone, request: Request):
    user = current_user(request); owner(user)
    try:
        phone = L.set_shop_phone(user["shop_id"], body.phone)
    except ValueError as e:
        raise HTTPException(422, str(e))
    L.log_activity(user, "shop_phone_updated", "Shop WhatsApp number updated")
    return {"ok": True, "has_phone": bool(phone), "phone_masked": L.mask_phone(phone)}


@app.get("/api/ledger")
def ledger_view(request: Request):
    user = current_user(request); shop_id = user["shop_id"]
    c = L.db()
    try:
        cust = c.execute("SELECT customer,SUM(total-paid) bal FROM txns WHERE shop_id=? AND kind IN('sale','payment') GROUP BY lower(customer) HAVING bal!=0 ORDER BY bal DESC", (shop_id,)).fetchall()
        recent = c.execute("SELECT id,ts,customer,kind,total,paid,note,created_by FROM txns WHERE shop_id=? ORDER BY id DESC LIMIT 8", (shop_id,)).fetchall()
    finally: c.close()
    owner_phone = L.shop_phone(shop_id)
    customers = []
    for row in cust:
        name, balance = row["customer"], L.n(row["bal"])
        phone = L.customer_phone(shop_id, name)
        msg = reminder_message(name, balance, user["shop"], owner_phone)
        customers.append({"customer": name, "bal": balance, "phone_masked": L.mask_phone(phone),
                          "has_phone": bool(phone), "link": reminder_link(msg, phone)})
    return {"shop": user["shop"], "customers": customers, "recent": [dict(r) for r in recent], "summary": L.summary(shop_id)}


@app.get("/api/export.csv")
def export(request: Request):
    user = current_user(request); owner(user)
    return PlainTextResponse(L.csv_text(user["shop_id"]), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=dukaanmitra.csv"})


@app.get("/api/health")
def health():
    return {"ok": True, "llm": bool(os.getenv("GEMINI_API_KEY")), "demo": os.getenv("SEED_DEMO", "0") == "1"}


app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True))
