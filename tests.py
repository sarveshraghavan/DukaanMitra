"""Parser, ledger, cookie auth, role isolation, and correction smoke tests."""
import asyncio, os, tempfile, httpx
from pathlib import Path

os.environ["DB_PATH"] = tempfile.mkdtemp() + "/test.db"
os.environ.pop("GEMINI_API_KEY", None)
os.environ["SEED_DEMO"] = "1"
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
check("Muthu 100 kudutharu", intent="payment", customer="Muthu", paid=100)
check("Ravi ainooru rupees ku goods vanginaru, irunooru kudutharu", intent="sale", total=500, paid=200)
check("ரவி ௫௦௦ ரூபாய் சாமான் வாங்கினார்", intent="sale", total=500)
check("Kumar ku 2 kilo arisi 120, 1 packet oil 150, 50 kudutharu", intent="sale", customer="Kumar", total=270, paid=50)
check("current bill 800 selavu", intent="expense", total=800)
check("Ravi innum evlo kadan vachirukaaru", intent="query", customer="Ravi")
check("Ravi ku reminder anuppu", intent="remind", customer="Ravi")
check("Ravi 200 illa 300", intent="edit", customer="Ravi", old=200, new=300)
check("last entry cancel pannu", intent="undo")
check("innaiku summary", intent="summary")
check("blah blah", intent="unknown")

async def api_tests():
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        main.startup()
        assert (await client.get("/api/health")).json()["llm"] is False
        assert (await client.get("/api/me")).status_code == 401
        owner = httpx.AsyncClient(transport=transport, base_url="http://test")
        cashier = httpx.AsyncClient(transport=transport, base_url="http://test")
        await owner.post("/api/login", json={"username":"selvam", "password":"demo123"})
        await cashier.post("/api/login", json={"username":"kavi", "password":"demo123"})
        assert (await owner.get("/api/activity")).status_code == 200
        assert (await owner.get("/api/export.csv")).status_code == 200
        assert (await cashier.get("/api/activity")).status_code == 403
        assert (await cashier.get("/api/export.csv")).status_code == 403
        os.environ.pop("WISPR_API_KEY", None)
        transcribe = await cashier.post("/api/transcribe", json={"audio":"dGVzdA==", "lang":"ta"})
        assert transcribe.json() == {"ok":False, "reason":"key_not_set"}
        os.environ["WISPR_API_KEY"] = "wispr-test-placeholder"
        async def fake_wispr(key, payload):
            assert key == "wispr-test-placeholder" and payload["language"] == ["ta"]
            assert "Ravi" in payload["context"]["dictionary_context"]
            return httpx.Response(200, json={"text":"Ravi 500 goods", "detected_language":"en"})
        original_wispr = main.wispr_call
        main.wispr_call = fake_wispr
        transcribe = await cashier.post("/api/transcribe", json={"audio":"dGVzdA==", "lang":"ta"})
        assert transcribe.json() == {"ok":True, "text":"Ravi 500 goods", "detected_language":"en"}
        main.wispr_call = original_wispr
        os.environ.pop("WISPR_API_KEY", None)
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
        assert "wa.me" in reminder["link"] and "%E0%AE" in reminder["link"]
        assert "Innaiku sales" in (await cashier.post("/api/parse", json={"text":"innaiku summary"})).json()["say"]
        assert "text/csv" in (await owner.get("/api/export.csv")).headers["content-type"]
        lakshmi = httpx.AsyncClient(transport=transport, base_url="http://test")
        await lakshmi.post("/api/login", json={"username":"lakshmi", "password":"demo123"})
        assert (await lakshmi.get("/api/ledger")).json()["customers"][0]["customer"] == "Anitha"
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
