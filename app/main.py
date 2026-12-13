import pathlib, time
from collections import defaultdict, deque
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from .catalog import ITEMS, CATALOG_VERSION, CATALOG_NOTE
from .engine import decide, replay, normalize_profile, preflight, DEMO_PROFILE
from .ai import try_ai

ROOT = pathlib.Path(__file__).resolve().parent.parent
app = FastAPI(title="Regret-Proof Santa")
_hits = defaultdict(deque)

def rate_limited(request):
    now, q = time.time(), _hits[request.client.host if request.client else "local"]
    while q and q[0] < now - 60: q.popleft()
    q.append(now)
    return len(q) > 60

@app.get("/health")
def health():
    return {"status": "ok", "catalog_version": CATALOG_VERSION, "catalog_items": len(ITEMS)}

@app.get("/api/catalog")
def catalog():
    return {"catalog_version": CATALOG_VERSION, "note": CATALOG_NOTE, "items": ITEMS}

@app.get("/api/demo-profile")
def demo_profile():
    return DEMO_PROFILE

@app.post("/api/decide")
async def api_decide(request: Request):
    if rate_limited(request):
        return JSONResponse({"error": "rate limited"}, status_code=429)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "object required"}, status_code=400)
    profile = normalize_profile(payload)
    ai_result = None
    # Pre-flight refusal happens before any AI call; demo seed is deterministic.
    if not preflight(profile) and not profile["demo_seed"] and not profile["candidate_ids"]:
        ai_result = try_ai(profile)
    result = decide(payload, ai_result=ai_result)
    result["ai_status"] = (ai_result or {}).get("ai_status")
    if result["mode"] == "catalog-only":
        result["mode_label"] = f"Catalog-only mode — AI debate unavailable ({result.get(chr(39)+chr(39)) or result.get('ai_status')})"
    elif result["mode"] == "live-ai":
        result["mode_label"] = "Live AI mode — Gemini shortlisted catalog gifts and wrote elf arguments; code gated them"
    else:
        result["mode_label"] = "Demo seed mode — deterministic fixture, no network"
    return result

@app.post("/api/replay")
async def api_replay(request: Request):
    if rate_limited(request):
        return JSONResponse({"error": "rate limited"}, status_code=429)
    payload = await request.json()
    profile = payload.get("profile", payload)
    return replay(profile, payload.get("expected_hash"), payload.get("expected_winner_id"))

@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")
