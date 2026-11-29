"""SQLite ledger, shop accounts, sessions, and owner activity."""
import csv, difflib, hashlib, hmac, io, os, re, secrets, sqlite3, time

DB = os.getenv("DB_PATH", "/data/ledger.db")
os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
PASSWORD_ROUNDS = 180_000
SESSION_SECONDS = 30 * 24 * 60 * 60

def db():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    return c

def ensure_schema():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS txns(id INTEGER PRIMARY KEY, ts REAL, "
                  "customer TEXT, kind TEXT, total REAL, paid REAL, note TEXT)")
        cols = {r["name"] for r in c.execute("PRAGMA table_info(txns)")}
        if "shop_id" not in cols:
            c.execute("ALTER TABLE txns ADD COLUMN shop_id INTEGER")
        if "created_by" not in cols:
            c.execute("ALTER TABLE txns ADD COLUMN created_by TEXT")
        c.executescript("""
            CREATE TABLE IF NOT EXISTS shops(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at REAL NOT NULL, phone TEXT);
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, shop_id INTEGER NOT NULL, username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_salt TEXT NOT NULL, password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('owner','cashier')), created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
                token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS activity(
                id INTEGER PRIMARY KEY, shop_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                username TEXT NOT NULL, action TEXT NOT NULL, details TEXT NOT NULL, ts REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS customer_phones(
                shop_id INTEGER NOT NULL, name_key TEXT NOT NULL, customer TEXT NOT NULL,
                phone TEXT NOT NULL, updated_at REAL NOT NULL,
                PRIMARY KEY(shop_id, name_key));
            CREATE INDEX IF NOT EXISTS ix_txns_shop_customer ON txns(shop_id, customer);
            CREATE INDEX IF NOT EXISTS ix_activity_shop_ts ON activity(shop_id, ts DESC);
        """)
        shop_cols = {r["name"] for r in c.execute("PRAGMA table_info(shops)")}
        if "phone" not in shop_cols:
            c.execute("ALTER TABLE shops ADD COLUMN phone TEXT")

ensure_schema()

def n(x):
    x = float(x or 0)
    return int(x) if x == int(x) else round(x, 2)

def normalize_phone(phone):
    """Return an Indian WhatsApp number as 91 + ten digits."""
    value = re.sub(r"[\s\-()\[\]]", "", str(phone or ""))
    if value.startswith("+91"):
        value = value[3:]
    elif value.startswith("0091"):
        value = value[4:]
    elif value.startswith("0"):
        value = value[1:]
    if not re.fullmatch(r"[6-9][0-9]{9}", value):
        raise ValueError("Enter a valid 10-digit Indian mobile number starting with 6, 7, 8 or 9.")
    return "91" + value

def mask_phone(phone):
    digits = str(phone or "")[-10:]
    return f"{digits[:5]} xxxxx" if len(digits) == 10 else ""

def _password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PASSWORD_ROUNDS).hex()

def create_shop(name, username, password):
    now = time.time()
    salt = secrets.token_hex(16)
    with db() as c:
        c.execute("INSERT INTO shops(name,created_at) VALUES(?,?)", (name.strip(), now))
        shop_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute("INSERT INTO users(shop_id,username,password_salt,password_hash,role,created_at) "
                  "VALUES(?,?,?,?,?,?)", (shop_id, username.strip(), salt, _password(password, salt), "owner", now))
        c.execute("UPDATE txns SET shop_id=? WHERE shop_id IS NULL", (shop_id,))
    return shop_id

def shop_phone(shop_id):
    r = db().execute("SELECT phone FROM shops WHERE id=?", (shop_id,)).fetchone()
    return r["phone"] if r else None

def set_shop_phone(shop_id, phone):
    normalized = normalize_phone(phone) if phone else None
    with db() as c:
        c.execute("UPDATE shops SET phone=? WHERE id=?", (normalized, shop_id))
    return normalized

def customer_phone(shop_id, customer):
    key = customer.strip().lower()
    r = db().execute("SELECT phone FROM customer_phones WHERE shop_id=? AND name_key=?", (shop_id, key)).fetchone()
    return r["phone"] if r else None

def set_customer_phone(shop_id, customer, phone):
    name = customer.strip()
    if not name:
        raise ValueError("Customer name is required.")
    normalized = normalize_phone(phone) if phone else None
    with db() as c:
        if normalized is None:
            c.execute("DELETE FROM customer_phones WHERE shop_id=? AND name_key=?", (shop_id, name.lower()))
        else:
            c.execute("INSERT INTO customer_phones(shop_id,name_key,customer,phone,updated_at) VALUES(?,?,?,?,?) "
                      "ON CONFLICT(shop_id,name_key) DO UPDATE SET customer=excluded.customer,phone=excluded.phone,updated_at=excluded.updated_at",
                      (shop_id, name.lower(), name, normalized, time.time()))
    return normalized

def add_user(shop_id, username, password, role="cashier"):
    salt = secrets.token_hex(16)
    with db() as c:
        c.execute("INSERT INTO users(shop_id,username,password_salt,password_hash,role,created_at) "
                  "VALUES(?,?,?,?,?,?)", (shop_id, username.strip(), salt, _password(password, salt), role, time.time()))
        return c.execute("SELECT last_insert_rowid()").fetchone()[0]

def authenticate(username, password):
    r = db().execute("SELECT u.*,s.name shop_name FROM users u JOIN shops s ON s.id=u.shop_id "
                     "WHERE u.username=? COLLATE NOCASE", (username.strip(),)).fetchone()
    if not r or not hmac.compare_digest(_password(password, r["password_salt"]), r["password_hash"]):
        return None
    return dict(id=r["id"], shop_id=r["shop_id"], shop=r["shop_name"], username=r["username"], role=r["role"])

def new_session(user_id):
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)",
                  (hashlib.sha256(token.encode()).hexdigest(), user_id, time.time() + SESSION_SECONDS))
    return token

def session_user(token):
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    r = db().execute("SELECT u.id,u.shop_id,u.username,u.role,s.name shop_name FROM sessions x "
                     "JOIN users u ON u.id=x.user_id JOIN shops s ON s.id=u.shop_id "
                     "WHERE x.token_hash=? AND x.expires_at>?", (token_hash, time.time())).fetchone()
    return (dict(id=r["id"], shop_id=r["shop_id"], shop=r["shop_name"], username=r["username"], role=r["role"])
            if r else None)

def revoke_session(token):
    if token:
        with db() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))

def log_activity(user, action, details=""):
    with db() as c:
        c.execute("INSERT INTO activity(shop_id,user_id,username,action,details,ts) VALUES(?,?,?,?,?,?)",
                  (user["shop_id"], user["id"], user["username"], action, details, time.time()))

def activity(shop_id, limit=100):
    return [dict(r) for r in db().execute(
        "SELECT username,action,details,ts FROM activity WHERE shop_id=? ORDER BY id DESC LIMIT ?",
        (shop_id, limit))]

def initialize(seed_demo=True):
    if not seed_demo:
        return
    owner_phone = os.getenv("DEMO_OWNER_PHONE", "").strip()
    customer_phone_value = os.getenv("DEMO_CUSTOMER_PHONE", "").strip()
    existing_demo = db().execute(
        "SELECT s.id FROM shops s JOIN users u ON u.shop_id=s.id "
        "WHERE s.name=? AND u.username=? COLLATE NOCASE AND u.role='owner' LIMIT 1",
        ("Selvam Stores", "selvam")).fetchone()
    if existing_demo:
        if owner_phone:
            set_shop_phone(existing_demo["id"], owner_phone)
        if customer_phone_value:
            set_customer_phone(existing_demo["id"], "Ravi", customer_phone_value)
        return
    if db().execute("SELECT 1 FROM shops LIMIT 1").fetchone():
        return
    existing = db().execute("SELECT COUNT(*) FROM txns").fetchone()[0]
    if existing:
        return
    now = time.time()
    old = now - 2 * 86400
    selvam = create_shop("Selvam Stores", "selvam", "demo123")
    if owner_phone:
        set_shop_phone(selvam, owner_phone)
    if customer_phone_value:
        set_customer_phone(selvam, "Ravi", customer_phone_value)
    add_user(selvam, "kavi", "demo123", "cashier")
    lakshmi = create_shop("Lakshmi Stores", "lakshmi", "demo123")
    def seed(shop_id, customer, kind, total, paid, note="demo", ts=old, created_by="selvam"):
        with db() as c:
            c.execute("INSERT INTO txns(ts,customer,kind,total,paid,note,shop_id,created_by) "
                      "VALUES(?,?,?,?,?,?,?,?)", (ts, customer, kind, total, paid, note, shop_id, created_by))
    seed(selvam, "Ravi", "sale", 350, 0)
    seed(selvam, "Ravi", "sale", 500, 200)
    seed(selvam, "Kumar", "sale", 1250, 0)
    seed(selvam, "Muthu", "sale", 500, 0)
    seed(selvam, "Murugan", "sale", 490, 0)
    seed(selvam, "Anand", "sale", 450, 0)
    seed(selvam, "Priya", "sale", 230, 0)
    seed(selvam, "Kumar", "sale", 320, 290, "today demo", now, "kavi")
    seed(selvam, None, "expense", 250, 0, "today demo rent", now)
    seed(lakshmi, "Ravi", "sale", 300, 0, created_by="lakshmi")
    seed(lakshmi, "Anitha", "sale", 500, 0, created_by="lakshmi")

def balance(name, shop_id=None):
    sql = "SELECT COALESCE(SUM(total-paid),0) FROM txns WHERE kind IN('sale','payment') AND lower(customer)=lower(?)"
    args = [name]
    if shop_id is not None:
        sql += " AND shop_id=?"; args.append(shop_id)
    r = db().execute(sql, args).fetchone()
    return n(r[0])

def resolve(name, shop_id=None):
    sql, args = "SELECT DISTINCT customer FROM txns WHERE customer IS NOT NULL", []
    if shop_id is not None:
        sql += " AND shop_id=?"; args.append(shop_id)
    known = {r[0].lower(): r[0] for r in db().execute(sql, args)}
    if name.lower() in known:
        return known[name.lower()], []
    key = lambda x: re.sub(r"(.)\1+", r"\1", x.lower().replace("ee", "i").replace("oo", "u"))
    same = [v for k, v in known.items() if key(k) == key(name)]
    if len(same) == 1:
        return same[0], []
    m = difflib.get_close_matches(name.lower(), list(known), n=3, cutoff=0.8)
    if len(m) == 1:
        return known[m[0]], []
    return name, [known[x] for x in m] if len(m) > 1 else []

def add(kind, customer, total, paid, note="", shop_id=None, created_by=None):
    with db() as c:
        c.execute("INSERT INTO txns(ts,customer,kind,total,paid,note,shop_id,created_by) VALUES(?,?,?,?,?,?,?,?)",
                  (time.time(), customer, kind, total, paid, note, shop_id, created_by))

def last(customer=None, shop_id=None):
    q, a = "SELECT * FROM txns WHERE 1=1", []
    if shop_id is not None:
        q += " AND shop_id=?"; a.append(shop_id)
    if customer:
        q += " AND lower(customer)=lower(?)"; a.append(customer)
    r = db().execute(q + " ORDER BY id DESC LIMIT 1", a).fetchone()
    return dict(r) if r else None

def undo(shop_id=None):
    r = last(shop_id=shop_id)
    if r:
        with db() as c:
            c.execute("DELETE FROM txns WHERE id=?", (r["id"],))
    return r

def edit_target(customer, old, shop_id=None):
    r = last(customer, shop_id)
    if not r:
        return None
    col = "total" if r["total"] == old else "paid" if r["paid"] == old else None
    return (r, col) if col else None

def edit(customer, old, new, shop_id=None):
    t = edit_target(customer, old, shop_id)
    if t:
        with db() as c:
            c.execute(f"UPDATE txns SET {t[1]}=? WHERE id=?", (new, t[0]["id"]))
    return t

def summary(shop_id=None):
    d0 = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    shop_filter = " AND shop_id=?" if shop_id is not None else ""
    args = (d0, shop_id) if shop_id is not None else (d0,)
    def q(sql):
        return n(db().execute(sql + shop_filter, args).fetchone()[0])
    pending_sql = "SELECT COALESCE(SUM(total-paid),0) FROM txns WHERE kind IN('sale','payment')"
    pending_args = ()
    if shop_id is not None:
        pending_sql += " AND shop_id=?"; pending_args = (shop_id,)
    return dict(sales=q("SELECT COALESCE(SUM(total),0) FROM txns WHERE kind='sale' AND ts>=?"),
                collected=q("SELECT COALESCE(SUM(paid),0) FROM txns WHERE kind IN('sale','payment') AND ts>=?"),
                expenses=q("SELECT COALESCE(SUM(total),0) FROM txns WHERE kind='expense' AND ts>=?"),
                outstanding=n(db().execute(pending_sql, pending_args).fetchone()[0]))

def csv_text(shop_id=None):
    o = io.StringIO(); w = csv.writer(o)
    w.writerow(["time", "customer", "kind", "total", "paid", "note", "entered_by"])
    sql, args = "SELECT * FROM txns", ()
    if shop_id is not None:
        sql += " WHERE shop_id=?"; args = (shop_id,)
    for r in db().execute(sql + " ORDER BY id", args):
        w.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(r["ts"])),
                    r["customer"], r["kind"], r["total"], r["paid"], r["note"], r["created_by"]])
    return "\ufeff" + o.getvalue()
