"""Smoke-check the local app after `docker compose up --build`."""
import json
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener

BASE = "http://127.0.0.1:3000"
opener = build_opener(HTTPCookieProcessor(CookieJar()))

def get(path):
    with opener.open(BASE + path, timeout=5) as r:
        return r.read()

def post(path, body):
    req = Request(BASE + path, data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json"})
    with opener.open(req, timeout=20) as r:
        return json.loads(r.read())

health = json.loads(get("/api/health"))
assert health == {"ok": True, "llm": False, "demo": True}, health
assert b"DukaanMitra" in get("/")
assert post("/api/login", {"username": "selvam", "password": "demo123"})["user"]["role"] == "owner"
sale = post("/api/parse", {"text": "Ravi 500 rupees ku goods vanginaru, 200 kudutharu"})
assert sale["intent"] == "sale" and (sale["total"], sale["paid"], sale["due"]) == (500, 200, 300), sale
saved = post("/api/commit", sale["draft"])
assert saved["balance"] == 950, saved
undo = post("/api/parse", {"text": "last entry cancel pannu"})
assert undo["draft"]["intent"] == "undo", undo
post("/api/commit", undo["draft"])
assert get("/api/export.csv").startswith(b"\xef\xbb\xbf")
print("SMOKE TESTS PASSED")
