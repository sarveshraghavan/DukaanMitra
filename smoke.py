"""Smoke-check the local app after `docker compose up --build`."""
import json
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:3000"

def get(path):
    with urlopen(BASE + path, timeout=5) as r:
        return r.read()

def post(path, body):
    req = Request(BASE + path, data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=20) as r:
        return json.loads(r.read())

health = json.loads(get("/api/health"))
assert health["ok"] is True and health["wispr"] is False, health
assert b"DukaanMitra" in get("/")
assert post("/api/transcribe", {"audio": "dGVzdA==", "lang": "ta"}) == {
    "ok": False, "reason": "key_not_set"}
sale = post("/api/parse", {"text": "Ravi 500 rupees ku goods vanginaru, 200 kudutharu"})
assert sale["intent"] == "sale" and "balance 300" in sale["say"], sale
assert get("/api/export.csv").startswith(b"\xef\xbb\xbf")
print("SMOKE TESTS PASSED")
