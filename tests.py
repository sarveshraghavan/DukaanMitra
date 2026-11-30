"""Parser, ledger, cookie auth, role isolation, and correction smoke tests."""
import asyncio, os, tempfile, httpx
from pathlib import Path

os.environ["DB_PATH"] = tempfile.mkdtemp() + "/test.db"
os.environ.pop("GEMINI_API_KEY", None)
os.environ["SEED_DEMO"] = "1"
os.environ["DEMO_OWNER_PHONE"] = "9000000002"
os.environ["DEMO_CUSTOMER_PHONE"] = "9000000001"
import ledger as L
from parser import rule_parse
import main

original_db = L.DB
L.DB = tempfile.mkdtemp() + "/fresh.db"
L.ensure_schema()
L.initialize(seed_demo=False)
with L.db() as fresh:
    assert fresh.execute("SELECT COUNT(*) FROM shops").fetchone()[0] == 0
    assert fresh.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
L.DB = original_db

MODEL = main.MODEL
assert MODEL == "gemini-2.5-flash", f"unexpected Gemini default model: {MODEL}"

def check(text, **want):
    got = rule_parse(text)
    for key, value in want.items():
        assert got.get(key) == value, f"{text!r}: {key}={got.get(key)!r}, wanted {value!r}"

check("Ravi 500 rupees ku goods vanginaru, 200 kudutharu", intent="sale", customer="Ravi", total=500, paid=200)
check("Divya amma 500 goods 200 gurudanga", intent="sale", total=500, paid=200)
check("இவ்வா வா 500 பூட்ஸ் 200 கொடுத்தாங்க", intent="sale", total=500, paid=200)
check("Muthu 100 kudutharu", intent="payment", customer="Muthu", paid=100)
check("Ravi ainooru rupees ku goods vanginaru, irunooru kudutharu", intent="sale", total=500, paid=200)
check("ரவி ௫௦௦ ரூபாய் சாமான் வாங்கினார்", intent="sale", total=500)
check("Kumar ku 2 kilo arisi 120, 1 packet oil 150, 50 kudutharu", intent="sale", customer="Kumar", total=270, paid=50)
check("current bill 800 selavu", intent="expense", total=800)
check("Ravi innum evlo kadan vachirukaaru", intent="query", customer="Ravi")
check("Ravi ku reminder anuppu", intent="remind", customer="Ravi")
check("Ravi number 9000000001", intent="set_phone", customer="Ravi", phone="9000000001")
check("Ravi 200 illa 300", intent="edit", customer="Ravi", old=200, new=300)
check("last entry cancel pannu", intent="undo")
check("innaiku summary", intent="summary")
check("blah blah", intent="unknown")

assert L.normalize_phone("9000000001") == "919000000001"
assert L.normalize_phone("+91 (9000) 000-001") == "919000000001"
assert L.normalize_phone("0091 9000 000001") == "919000000001"
assert L.normalize_phone("0-9000-000001") == "919000000001"
for invalid_phone in ("900000001", "5000000000"):
    try:
        L.normalize_phone(invalid_phone)
        raise AssertionError("invalid phone number was accepted")
    except ValueError as e:
        assert "10-digit Indian mobile" in str(e)

legacy_db = tempfile.mkdtemp() + "/legacy.db"
before_db = L.DB
L.DB = legacy_db
with L.db() as legacy:
    legacy.execute("CREATE TABLE shops(id INTEGER PRIMARY KEY,name TEXT NOT NULL,created_at REAL NOT NULL)")
    legacy.execute("CREATE TABLE txns(id INTEGER PRIMARY KEY,ts REAL,customer TEXT,kind TEXT,total REAL,paid REAL,note TEXT,shop_id INTEGER,created_by TEXT)")
L.ensure_schema()
with L.db() as migrated:
    assert "phone" in {row["name"] for row in migrated.execute("PRAGMA table_info(shops)")}
    assert migrated.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_phones'").fetchone()
L.DB = before_db

empty_seed_db = tempfile.mkdtemp() + "/empty-seed.db"
L.DB = empty_seed_db
saved_demo_phones = {key: os.environ.get(key) for key in ("DEMO_OWNER_PHONE", "DEMO_CUSTOMER_PHONE")}
os.environ["DEMO_OWNER_PHONE"] = ""
os.environ["DEMO_CUSTOMER_PHONE"] = ""
L.ensure_schema()
L.initialize(seed_demo=True)
selvam_id = L.db().execute("SELECT id FROM shops WHERE name=?", ("Selvam Stores",)).fetchone()[0]
assert L.shop_phone(selvam_id) is None and L.customer_phone(selvam_id, "Ravi") is None
for key, value in saved_demo_phones.items():
    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value
L.DB = original_db

async def api_tests():
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        main.startup()
        assert (await client.get("/api/health")).json() == {"ok":True, "llm":False, "demo":True}
        assert (await client.get("/api/me")).status_code == 401
        owner = httpx.AsyncClient(transport=transport, base_url="http://test")
        cashier = httpx.AsyncClient(transport=transport, base_url="http://test")
        await owner.post("/api/login", json={"username":"selvam", "password":"demo123"})
        await cashier.post("/api/login", json={"username":"kavi", "password":"demo123"})
        original_llm_parse = main.llm_parse
        async def wrong_payment_parse(_text):
            return {"intent":"payment", "customer":"Divya", "total":0, "paid":500}
        main.llm_parse = wrong_payment_parse
        parsed_voice = (await owner.post("/api/parse", json={"text":"இவ்வா வா 500 பூட்ஸ் 200 கொடுத்தாங்க"})).json()
        assert parsed_voice["draft"]["intent"] == "sale"
        assert parsed_voice["draft"]["total"] == 500 and parsed_voice["draft"]["paid"] == 200
        main.llm_parse = original_llm_parse
        assert (await owner.get("/api/shop-phone")).json()["phone_masked"] == "90000 xxxxx"
        seeded_ravi = next(c for c in (await owner.get("/api/ledger")).json()["customers"] if c["customer"] == "Ravi")
        assert seeded_ravi["phone_masked"] == "90000 xxxxx" and "919000000001" in seeded_ravi["link"]
        assert (await cashier.get("/api/shop-phone")).status_code == 403
        assert (await cashier.post("/api/shop-phone", json={"phone":"9000000003"})).status_code == 403
        assert (await owner.post("/api/customer-phone", json={"customer":"Ravi", "phone":""})).status_code == 200
        assert L.customer_phone((await owner.get("/api/me")).json()["user"]["shop_id"], "Ravi") is None
        assert (await cashier.post("/api/customer-phone", json={"customer":"Ravi", "phone":"9000000006"})).status_code == 200
        assert L.customer_phone((await owner.get("/api/me")).json()["user"]["shop_id"], "Ravi") == "919000000006"
        await cashier.post("/api/customer-phone", json={"customer":"Ravi", "phone":""})
        phone_preview = (await cashier.post("/api/parse", json={"text":"Ravi phone +91 9000 000001"})).json()
        assert phone_preview["intent"] == "set_phone" and phone_preview["phone_masked"] == "90000 xxxxx"
        assert (await cashier.post("/api/commit", json=phone_preview["draft"])).status_code == 200
        assert L.customer_phone((await owner.get("/api/me")).json()["user"]["shop_id"], "Ravi") == "919000000001"
        ravi_row = next(c for c in (await owner.get("/api/ledger")).json()["customers"] if c["customer"] == "Ravi")
        assert ravi_row["phone_masked"] == "90000 xxxxx" and ravi_row["has_phone"]
        assert "919000000001" in ravi_row["link"]
        assert "9000000001" not in str((await owner.get("/api/activity")).json())
        await owner.post("/api/shop-phone", json={"phone":"+91 90000 000002"})
        assert (await owner.get("/api/activity")).status_code == 200
        assert (await owner.get("/api/export.csv")).status_code == 200
        assert (await cashier.get("/api/activity")).status_code == 403
        assert (await cashier.get("/api/export.csv")).status_code == 403
        parsed = (await cashier.post("/api/parse", json={"text":"Ravi 500 rupees ku goods vanginaru, 200 kudutharu"})).json()
        assert parsed["intent"] == "sale" and (parsed["total"], parsed["paid"], parsed["due"], parsed["balance_after"]) == (500, 200, 300, 950)
        corrected = (await cashier.post("/api/preview", json={"text":"500 illa 600", "draft":parsed["draft"]})).json()
        assert corrected["total"] == 600 and corrected["due"] == 400 and corrected["balance_after"] == 1050
        corrected2 = (await cashier.post("/api/preview", json={"text":"illa 600", "draft":parsed["draft"]})).json()
        assert corrected2["total"] == 600
        assert (await cashier.post("/api/commit", json=parsed["draft"])).status_code == 200
        assert "950" in (await cashier.post("/api/parse", json={"text":"Ravee innum evlo kadan vachirukaaru"})).json()["say"]
        multi = (await cashier.post("/api/parse", json={"text":"Kumar ku 2 kilo arisi 120, 1 packet oil 150, 50 kudutharu"})).json()
        assert multi["total"] == 270 and multi["paid"] == 50 and len(multi["draft"]["note"].split(";")) == 2
        edit = (await owner.post("/api/parse", json={"text":"Ravi 200 illa 300"})).json()
        assert edit["intent"] == "edit" and edit["draft"]["new"] == 300
        undo = (await owner.post("/api/parse", json={"text":"last entry cancel pannu"})).json()
        assert undo["intent"] == "undo" and (await owner.post("/api/commit", json=undo["draft"])).status_code == 200
        reminder = (await cashier.post("/api/parse", json={"text":"Ravi ku reminder anuppu"})).json()
        assert reminder["link"].startswith("https://wa.me/919000000001?text=") and "%E0%AE" in reminder["link"]
        assert "+919000000002" in reminder["message"] and "Selvam Stores" in reminder["message"] and "அழைக்கவும்" in reminder["message"]
        assert "%2B919000000002" in reminder["link"]
        await cashier.post("/api/customer-phone", json={"customer":"Ravi", "phone":""})
        assert not (await cashier.get("/api/ledger")).json()["customers"][0]["has_phone"]
        no_phone = (await cashier.post("/api/parse", json={"text":"Ravi ku reminder anuppu"})).json()
        assert no_phone["link"].startswith("https://wa.me/?text=") and "Ravi oda number illa, add pannunga" in no_phone["say"]
        assert "Innaiku sales" in (await cashier.post("/api/parse", json={"text":"innaiku summary"})).json()["say"]
        assert "text/csv" in (await owner.get("/api/export.csv")).headers["content-type"]
        lakshmi = httpx.AsyncClient(transport=transport, base_url="http://test")
        await lakshmi.post("/api/login", json={"username":"lakshmi", "password":"demo123"})
        assert (await lakshmi.get("/api/ledger")).json()["customers"][0]["customer"] == "Anitha"
        assert L.customer_phone((await lakshmi.get("/api/me")).json()["user"]["shop_id"], "Ravi") is None
        await lakshmi.post("/api/customer-phone", json={"customer":"Ravi", "phone":"9000000005"})
        assert L.customer_phone((await lakshmi.get("/api/me")).json()["user"]["shop_id"], "Ravi") == "919000000005"
        assert L.customer_phone((await owner.get("/api/me")).json()["user"]["shop_id"], "Ravi") is None
        lakshmi_ravi = next(c for c in (await lakshmi.get("/api/ledger")).json()["customers"] if c["customer"] == "Ravi")
        assert "919000000005" in lakshmi_ravi["link"]
        os.environ["SEED_DEMO"] = "0"
        assert (await client.get("/api/health")).json()["demo"] is False
        await owner.aclose(); await cashier.aclose(); await lakshmi.aclose()

if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
asyncio.run(api_tests())
html = (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
assert "localStorage" not in html and "parseAndExecute" not in html
assert "Confirm before save" in html and "Total balance after saving" in html
assert "@latest" not in html and "cdn.tailwindcss.com" not in html
assert "textContent=c.customer" in html and "id=\"dBalance\"" in html and "id=\"loader\"" in html
assert "onclick=" not in html
print("ALL TESTS PASSED")
