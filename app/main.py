import asyncio, json, pathlib, time
from collections import defaultdict, deque
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from .catalog import ITEMS, CATALOG_VERSION, CATALOG_NOTE
from .engine import decide, replay, normalize_profile, preflight, DEMO_PROFILE
from .ai import try_ai

ROOT = pathlib.Path(__file__).resolve().parent.parent
app = FastAPI(title="Regret-Proof Santa", docs_url=None, redoc_url=None, openapi_url=None)
_hits = defaultdict(deque)
_global_hits = deque()
MAX_BODY = 64 * 1024

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.url.path.startswith("/api/"):
        # Responses echo the recipient profile; never let caches store them.
        response.headers["Cache-Control"] = "no-store"
    return response

def json_content_type_ok(request):
    """POST endpoints require application/json. This blocks cross-site
    'simple request' / form posts (text/plain) that skip CORS preflight
    and would otherwise burn Gemini quota from a victim's browser."""
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    return ctype == "application/json"

def rate_limited(request):
    now = time.monotonic()
    # Global cap: rotating spoofed X-Forwarded-For values (trusted proxy
    # headers) must not bypass limits or burn Gemini quota unbounded.
    while _global_hits and _global_hits[0] < now - 60: _global_hits.popleft()
    _global_hits.append(now)
    if len(_global_hits) > 300: return True
    if len(_hits) > 10000:  # hard-bound memory from many distinct clients
        for k in [k for k, q in _hits.items() if not q or q[-1] < now - 60]:
            del _hits[k]
        while len(_hits) > 10000:
            _hits.pop(next(iter(_hits)))
    q = _hits[request.client.host if request.client else "local"]
    while q and q[0] < now - 60: q.popleft()
    q.append(now)
    return len(q) > 60

async def read_json_object(request):
    """Returns (payload, error_response). Caps body size; object only."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return None, JSONResponse({"error": "payload too large"}, status_code=413)
    try:
        payload = json.loads(body) if body else None
    except Exception:
        return None, JSONResponse({"error": "invalid JSON"}, status_code=400)
    if not isinstance(payload, dict):
        return None, JSONResponse({"error": "object required"}, status_code=400)
    return payload, None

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
    if not json_content_type_ok(request):
        return JSONResponse({"error": "application/json required"}, status_code=415)
    if rate_limited(request):
        return JSONResponse({"error": "rate limited"}, status_code=429)
    payload, err = await read_json_object(request)
    if err: return err
    profile = normalize_profile(payload)
    ai_result = None
    # Pre-flight refusal happens before any AI call; demo seed is deterministic.
    # Blocking Gemini call runs in a thread so /health stays responsive.
    if not preflight(profile) and not profile["demo_seed"] and not profile["candidate_ids"]:
        ai_result = await asyncio.to_thread(try_ai, profile)
    result = decide(payload, ai_result=ai_result)
    result["ai_status"] = "ok" if (ai_result or {}).get("ai_status") == "ok" else "unavailable"
    if result["mode"] == "catalog-only":
        result["mode_label"] = "Catalog-only mode — AI debate unavailable"
    elif result["mode"] == "live-ai":
        result["mode_label"] = "Live AI mode — Gemini shortlisted catalog gifts and wrote elf arguments; code gated them"
    else:
        result["mode_label"] = "Demo seed mode — deterministic fixture, no network"
    return result

@app.post("/api/replay")
async def api_replay(request: Request):
    if not json_content_type_ok(request):
        return JSONResponse({"error": "application/json required"}, status_code=415)
    if rate_limited(request):
        return JSONResponse({"error": "rate limited"}, status_code=429)
    payload, err = await read_json_object(request)
    if err: return err
    profile = payload.get("profile", payload)
    if not isinstance(profile, dict):
        return JSONResponse({"error": "profile object required"}, status_code=400)
    return replay(profile, payload.get("expected_hash"), payload.get("expected_winner_id"))

@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")
