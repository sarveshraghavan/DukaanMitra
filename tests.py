import asyncio, httpx, json, os, tempfile
from pathlib import Path
os.environ["DB_PATH"] = tempfile.mkdtemp() + "/t.db"
os.environ.pop("GEMINI_MODEL", None)
from parser import rule_parse as P
import ledger as L
import main
MODEL = main.MODEL

assert MODEL == "gemini-3.5-flash-lite", f"unexpected Gemini default model: {MODEL}"

def check(text, **want):
    got = P(text)
    for k, v in want.items():
        assert got.get(k) == v, f"{text!r}: {k}={got.get(k)!r}, wanted {v!r} ({got})"

check("Ravi 500 rupees ku goods vanginaru, 200 kudutharu, balance credit la podu", intent="sale", customer="Ravi", total=500, paid=200)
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

L.add("sale", "Ravi", 500, 200, "x")
assert L.balance("ravi") == 300
L.add("payment", "Ravi", 0, 100)
assert L.balance("Ravi") == 200
assert L.resolve("Ravee") == ("Ravi", []) and L.resolve("Zed") == ("Zed", [])
assert L.edit("Ravi", 100, 150) and L.balance("Ravi") == 150
assert L.undo()["kind"] == "payment" and L.balance("Ravi") == 300
assert L.summary()["outstanding"] == 300 and "Ravi" in L.csv_text()
html = (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
assert "[hidden]{display:none!important}" in html, "hidden UI controls must stay hidden"
assert 'id="act" hidden' in html and 'id="wa" hidden' in html

L.add("sale", "Saved Customer", 1, 0, "wispr context test")
original_call = main.wispr_call
original_key = os.environ.get("WISPR_API_KEY")
test_key = "wispr-test-key"
os.environ["WISPR_API_KEY"] = test_key
captured = {}

async def fake_success(key, payload):
    captured.update(key=key, payload=payload)
    return httpx.Response(200, json={"text": "Ravi 500 goods", "detected_language": "en"})

async def fake_401(key, payload):
    return httpx.Response(401, json={"detail": f"rejected {test_key}"})

async def fake_timeout(key, payload):
    raise httpx.TimeoutException(f"timeout {test_key}")

async def fake_empty(key, payload):
    return httpx.Response(200, json={"text": "  ", "detected_language": "ta"})

try:
    main.wispr_call = fake_success
    result = asyncio.run(main.transcribe(main.Transcription(audio="dGVzdA==", lang="ta")))
    assert result == {"ok": True, "text": "Ravi 500 goods", "detected_language": "en"}
    assert captured["key"] == test_key and captured["payload"]["language"] == ["ta"]
    assert "Saved Customer" in captured["payload"]["context"]["dictionary_context"]
    assert test_key not in json.dumps(result)

    main.wispr_call = fake_401
    result = asyncio.run(main.transcribe(main.Transcription(audio="dGVzdA==", lang="en")))
    assert result == {"ok": False, "reason": "upstream_http_401"}
    assert test_key not in json.dumps(result) and "rejected" not in json.dumps(result)

    main.wispr_call = fake_timeout
    assert asyncio.run(main.transcribe(main.Transcription(audio="dGVzdA==", lang="en"))) == {
        "ok": False, "reason": "timeout"}

    main.wispr_call = fake_empty
    assert asyncio.run(main.transcribe(main.Transcription(audio="dGVzdA==", lang="en"))) == {
        "ok": False, "reason": "empty_text"}

    del os.environ["WISPR_API_KEY"]
    assert asyncio.run(main.transcribe(main.Transcription(audio="dGVzdA==", lang="ta"))) == {
        "ok": False, "reason": "key_not_set"}
    assert main.health()["wispr"] is False
finally:
    main.wispr_call = original_call
    if original_key is None:
        os.environ.pop("WISPR_API_KEY", None)
    else:
        os.environ["WISPR_API_KEY"] = original_key
print("ALL TESTS PASSED")
