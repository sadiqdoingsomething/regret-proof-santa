"""Optional live Gemini boundary. Key only from GEMINI_API_KEY env var."""
import json, os, time, urllib.request, urllib.error
from .catalog import ITEMS, BY_ID
from .engine import retrieve

def try_ai(profile):
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        return {"ai_status":"no_key"}
    model = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
    pool = retrieve(profile, 18)
    catalog = [{"id": i["id"], "name": i["name"], "tags": i["tags"],
                "price_low": i["price_low"], "price_high": i["price_high"]} for i in pool]
    prompt = (
        "You are the AI inside Santa's Workshop Gift Finder. Choose 9 gift IDs ONLY from this catalog "
        "for the recipient, then write elf arguments, each argument and objection under 25 words. Return ONLY JSON: "
        '{"shortlist_ids":[9 catalog ids],"elf_text":{"practical":{"argument":"...","objection":"..."},'
        '"sentimental":{"argument":"...","objection":"..."},"chaotic":{"argument":"...","objection":"..."}}}\n'
        f"Recipient profile: {json.dumps(profile)}\nCatalog: {json.dumps(catalog)}")
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2, "maxOutputTokens": 4096, "thinkingConfig": {"thinkingBudget": 0}}}).encode()
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body, headers={"Content-Type": "application/json", "x-goog-api-key": key}, method="POST")
    try:
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode())
                break
            except urllib.error.HTTPError as e:
                if e.code in (429, 503) and attempt == 0:
                    time.sleep(3); continue
                raise
        text = "".join(part.get("text","") for part in data["candidates"][0]["content"]["parts"])
        t = text.strip().strip("`")
        if t.lower().startswith("json"): t = t[4:].strip()
        parsed = json.loads(t[t.index("{"):t.rindex("}")+1])
    except urllib.error.HTTPError as e:
        return {"ai_status": f"http_{e.code}"}
    except Exception as e:
        return {"ai_status": type(e).__name__}
    ids = [i for i in parsed.get("shortlist_ids", []) if i in BY_ID][:9]
    if len(ids) < 3:
        return {"ai_status":"bad_shortlist"}
    elf_text = parsed.get("elf_text") if isinstance(parsed.get("elf_text"), dict) else {}
    clean = {}
    for k in ("practical", "sentimental", "chaotic"):
        v = elf_text.get(k) or {}
        if isinstance(v, dict) and v.get("argument"):
            clean[k] = {"argument": str(v["argument"])[:600],
                        "objection": str(v.get("objection") or "")[:600]}
    return {"shortlist_ids": ids, "elf_text": clean, "ai_status":"ok"}
