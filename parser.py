"""Offline Tamil/Tanglish rule parser: numbers in words, items, edits, reminders."""
import re

TA_DIGITS = str.maketrans("௦௧௨௩௪௫௬௭௮௯", "0123456789")
NUMW = {"ஆயிரம்": 1000, "aayiram": 1000, "ayiram": 1000, "ஐநூறு": 500, "ainooru": 500,
        "நானூறு": 400, "naanooru": 400, "முன்னூறு": 300, "munnooru": 300, "இருநூறு": 200,
        "irunooru": 200, "நூறு": 100, "nooru": 100, "ஐம்பது": 50, "aimbathu": 50,
        "இருபது": 20, "irupathu": 20, "irubathu": 20, "பத்து": 10, "pathu": 10}
PAID = ("kudu", "kodu", "paid", "thand", "tharu", "thara", "செலுத்", "கொடு")
EXPENSE = ("selavu", "expense", "செலவு", "spent", "rent", "current bill")
SUMMARY = ("summary", "today", "innaiku", "inniku", "இன்று", "இன்னைக்கு")
QUERY = ("evlo", "எவ்வளவு", "how much", "kadan", "கடன்", "baaki")
REMIND = ("remind", "ninaivu", "நினைவூட்டு", "anuppu")
UNDO = r"\b(undo|cancel pannu|last entry|kadaisi entry|thirumba edu)\b|கடைசி"
STOP = {"rupees", "rupee", "rs", "ku", "kku", "innaiku", "today", "indha", "ippo", "innum",
        "kilo", "kg", "the", "a", "number", "phone", "mobile", "whatsapp"}
NOISE = {"reminder", "remind", "anuppu", "evlo", "kadan", "summary", "undo", "cancel", "illa",
         "number", "phone", "mobile", "whatsapp"}
PHONE = re.compile(r"\b(?:number|phone|mobile|whatsapp)\s*(?::|is)?\s*([\d+()\-\[\] ]+)", re.I)
ITEM = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|kilos?|l|lit(?:re|er)|packet|pkt|pcs|piece|dozen)"
                  r"\s+([a-z\u0B80-\u0BFF]+)\s+(\d+)")

def normalize(text):
    t = text.lower().translate(TA_DIGITS)
    for k in sorted(NUMW, key=len, reverse=True):  # longest first: irunooru before nooru
        t = t.replace(k, f" {NUMW[k]} ")
    return re.sub(r"\s+", " ", t).strip()

def has(t, keys):
    return any(k in t for k in keys)

def customer_name(t):
    for m in re.finditer(r"([a-z\u0B80-\u0BFF]+)\s+(?:ku|kku|kitta|kitte|கிட்ட)(?=\s|$)", t):
        if m.group(1) not in STOP:
            return m.group(1).title()
    for w in re.findall(r"[a-z\u0B80-\u0BFF]+", t):
        if w not in STOP and w not in NOISE:
            return w.title()
    return None

def rule_parse(text):
    t = normalize(text)
    if re.search(UNDO, t):
        return dict(intent="undo")
    name = customer_name(t)
    phone_match = PHONE.search(t)
    if phone_match:
        return dict(intent="set_phone", customer=name, phone=phone_match.group(1).strip())
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:illa|illai|இல்ல|not)\s*(\d+(?:\.\d+)?)", t)
    if m:
        return dict(intent="edit", customer=name, old=float(m.group(1)), new=float(m.group(2)))
    if has(t, REMIND):
        return dict(intent="remind", customer=name)
    items = [dict(qty=float(q), unit=u, name=i, price=float(p)) for q, u, i, p in ITEM.findall(t)]
    t2 = ITEM.sub(" ", t)
    nums = [(m.start(), float(m.group())) for m in re.finditer(r"\d+(?:\.\d+)?", t2)]
    if not nums and not items:
        if has(t, SUMMARY):
            return dict(intent="summary")
        if has(t, QUERY):
            return dict(intent="query", customer=name)
        return dict(intent="unknown")
    if has(t, EXPENSE) and not items:
        return dict(intent="expense", total=nums[0][1], customer=None)
    paid = total = 0.0
    for pos, v in nums:  # a number followed closely by "kudutharu"/"paid" is money received
        if has(t2[pos:pos + 28], PAID):
            paid = paid or v
        elif not items:
            total = total or v
    if items:
        total = sum(i["price"] for i in items)
    return dict(intent="sale" if total else "payment", customer=name, total=total, paid=paid, items=items)
