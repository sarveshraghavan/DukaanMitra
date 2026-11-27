"""SQLite ledger: balances, fuzzy customer match, undo/edit, summary, CSV export."""
import os, re, io, csv, time, sqlite3, difflib

DB = os.getenv("DB_PATH", "/data/ledger.db")
os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)

def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c

with db() as _c:
    _c.execute("CREATE TABLE IF NOT EXISTS txns(id INTEGER PRIMARY KEY, ts REAL, "
               "customer TEXT, kind TEXT, total REAL, paid REAL, note TEXT)")

def n(x):
    x = float(x or 0)
    return int(x) if x == int(x) else round(x, 2)

def balance(name):
    r = db().execute("SELECT COALESCE(SUM(total-paid),0) FROM txns WHERE kind IN('sale','payment') "
                     "AND lower(customer)=lower(?)", (name,)).fetchone()
    return n(r[0])

def resolve(name):
    """Return (name, ambiguous_candidates). Fuzzy-matches 'Ravee' to 'Ravi'."""
    known = {r[0].lower(): r[0] for r in db().execute(
        "SELECT DISTINCT customer FROM txns WHERE customer IS NOT NULL")}
    if name.lower() in known:
        return known[name.lower()], []
    key = lambda x: re.sub(r"(.)\1+", r"\1", x.lower().replace("ee", "i").replace("oo", "u"))
    same = [v for k, v in known.items() if key(k) == key(name)]  # Ravee == Ravi, Raviii == Ravi
    if len(same) == 1:
        return same[0], []
    m = difflib.get_close_matches(name.lower(), list(known), n=3, cutoff=0.8)
    if len(m) == 1:
        return known[m[0]], []
    return name, [known[x] for x in m] if len(m) > 1 else []

def add(kind, customer, total, paid, note=""):
    with db() as c:
        c.execute("INSERT INTO txns(ts,customer,kind,total,paid,note) VALUES(?,?,?,?,?,?)",
                  (time.time(), customer, kind, total, paid, note))

def last(customer=None):
    q, a = "SELECT * FROM txns", ()
    if customer:
        q, a = q + " WHERE lower(customer)=lower(?)", (customer,)
    r = db().execute(q + " ORDER BY id DESC LIMIT 1", a).fetchone()
    return dict(r) if r else None

def undo():
    r = last()
    if r:
        with db() as c:
            c.execute("DELETE FROM txns WHERE id=?", (r["id"],))
    return r

def edit_target(customer, old):
    r = last(customer)
    if not r:
        return None
    col = "total" if r["total"] == old else "paid" if r["paid"] == old else None
    return (r, col) if col else None

def edit(customer, old, new):
    t = edit_target(customer, old)
    if t:
        with db() as c:
            c.execute(f"UPDATE txns SET {t[1]}=? WHERE id=?", (new, t[0]["id"]))
    return t

def summary():
    d0 = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    q = lambda sql: n(db().execute(sql, (d0,)).fetchone()[0])
    return dict(
        sales=q("SELECT COALESCE(SUM(total),0) FROM txns WHERE kind='sale' AND ts>=?"),
        collected=q("SELECT COALESCE(SUM(paid),0) FROM txns WHERE kind IN('sale','payment') AND ts>=?"),
        expenses=q("SELECT COALESCE(SUM(total),0) FROM txns WHERE kind='expense' AND ts>=?"),
        outstanding=n(db().execute("SELECT COALESCE(SUM(total-paid),0) FROM txns "
                                   "WHERE kind IN('sale','payment')").fetchone()[0]))

def csv_text():
    o = io.StringIO()
    w = csv.writer(o)
    w.writerow(["time", "customer", "kind", "total", "paid", "note"])
    for r in db().execute("SELECT * FROM txns ORDER BY id"):
        w.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(r["ts"])),
                    r["customer"], r["kind"], r["total"], r["paid"], r["note"]])
    return "\ufeff" + o.getvalue()
