"""Offline Tamil/Tanglish rule parser: numbers in words, items, edits, reminders."""
import re
from difflib import get_close_matches

TA_DIGITS = str.maketrans("௦௧௨௩௪௫௬௭௮௯", "0123456789")
NUMW = {"ஆயிரம்": 1000, "aayiram": 1000, "ayiram": 1000, "ஐநூறு": 500, "ainooru": 500,
        "நானூறு": 400, "naanooru": 400, "முன்னூறு": 300, "munnooru": 300, "இருநூறு": 200,
        "irunooru": 200, "நூறு": 100, "nooru": 100, "ஐம்பது": 50, "aimbathu": 50,
        "இருபது": 20, "irupathu": 20, "irubathu": 20, "பத்து": 10, "pathu": 10}
PAID = ("kudu", "kodu", "paid", "thand", "tharu", "thara", "gurud", "செலுத்", "கொடு", "கொடுத்த")
PAID_WORDS = ("kudutharanga", "kuduthanga", "kodutharanga", "koduthanga",
              "thandhanga", "thandharanga", "gurudanga", "gurudharanga", "paid")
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


def is_paid(segment):
    """Recognize payment language only within the text attached to one amount."""
    s = segment.lower()
    if has(s, PAID):
        return True
    words = re.findall(r"[a-z]+", s)
    return any(get_close_matches(word, PAID_WORDS, n=1, cutoff=0.84) for word in words)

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
    nums = [(m.start(), m.end(), float(m.group())) for m in re.finditer(r"\d+(?:\.\d+)?", t2)]
    if not nums and not items:
        if has(t, SUMMARY):
            return dict(intent="summary")
        if has(t, QUERY):
            return dict(intent="query", customer=name)
        return dict(intent="unknown")
    if has(t, EXPENSE) and not items:
        return dict(intent="expense", total=nums[0][2], customer=None)
    paid = total = 0.0
    for i, (pos, end, v) in enumerate(nums):
        # Stop at the next amount so a later payment verb cannot relabel the bill total.
        next_start = nums[i + 1][0] if i + 1 < len(nums) else len(t2)
        previous_end = nums[i - 1][1] if i else 0
        after = t2[end:next_start]
        before = t2[max(previous_end, pos - 12):pos]
        if is_paid(after) or is_paid(before):
            paid += v
        elif not items:
            total = total or v
    if items:
        total = sum(i["price"] for i in items)
    return dict(intent="sale" if total else "payment", customer=name, total=total, paid=paid, items=items)
