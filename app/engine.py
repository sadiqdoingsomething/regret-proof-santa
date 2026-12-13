"""Deterministic decision engine for Regret-Proof Santa.

AI may propose and argue. Code gates. Santa can only pick an ELIGIBLE gift.
Evidence wording: decisions are verified against the supplied catalog and the
declared rules only -- catalog facts are not independently verified.
"""
import hashlib, json, math, re
from .catalog import ITEMS, BY_ID, CATALOG_VERSION

DEMO_PROFILE = {
    "recipient": "Dad", "interests": ["fishing", "outdoors"], "budget": 40,
    "already_owns": ["fishing rod"], "dislikes": [], "scent_sensitive": True,
    "no_alcohol": False, "no_subscription": True, "space": "small",
    "need_by_days": 3, "ambiguous_clue": "", "demo_seed": True,
}
DEMO_CANDIDATES = ["scented-lure-kit", "fishing-rod", "premium-fishing-reel",
    "fishing-journal", "compact-outdoor-notebook", "fishing-rod-holder",
    "tackle-organizer", "waterproof-gloves", "fishing-experience-voucher"]

def _clean(v, limit):
    if isinstance(v, bool) or not isinstance(v, (str, int, float)): return ""
    if isinstance(v, float) and not math.isfinite(v): return ""
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(v))[:limit].strip()

def _list(v, limit=60):
    if v is None: return []
    if isinstance(v, list):
        out = []
        for x in v[:50]:
            t = _clean(x, limit)
            if t: out.append(t)
            if len(out) >= 10: break
        return out
    if isinstance(v, (str, int, float)) and not isinstance(v, bool):
        return [x.strip()[:limit] for x in re.split(r"[,;]", _clean(v, 2000)) if x.strip()][:10]
    return []

def _bool(v, default=False):
    if isinstance(v, bool): return v
    if isinstance(v, str): return v.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(v, (int, float)) and math.isfinite(v): return bool(v)
    return default

def normalize_profile(p):
    if not isinstance(p, dict): p = {}
    budget = p.get("budget_override", p.get("budget"))
    if isinstance(budget, bool): budget = None
    try: budget = float(budget) if budget not in (None, "") else None
    except (TypeError, ValueError, OverflowError): budget = None
    if budget is not None and (not math.isfinite(budget) or budget > 1_000_000): budget = None
    need = p.get("need_by_days")
    if isinstance(need, bool): need = None
    try: need = int(need) if need not in (None, "") else None
    except (TypeError, ValueError, OverflowError): need = None
    if need is not None and not (0 <= need <= 3650): need = None
    space = _clean(p.get("space"), 20).lower()
    cand = []
    for cid in _list(p.get("candidate_ids"), 80):
        if cid not in cand: cand.append(cid)
    return {
        "recipient": _clean(p.get("recipient"), 60) or "Someone",
        "interests": list(dict.fromkeys(x.lower()[:40] for x in _list(p.get("interests"), 40)))[:10],
        "budget": budget,
        "already_owns": [x.lower()[:60] for x in _list(p.get("already_owns"))][:10],
        "dislikes": [x.lower()[:40] for x in _list(p.get("dislikes"), 40)][:10],
        "scent_sensitive": _bool(p.get("scent_sensitive")),
        "no_alcohol": _bool(p.get("no_alcohol")),
        "no_subscription": _bool(p.get("no_subscription", True), True),
        "space": space if space in ("any", "small", "medium", "large") else "any",
        "need_by_days": need,
        "ambiguous_clue": _clean(p.get("ambiguous_clue"), 200),
        "demo_seed": _bool(p.get("demo_seed")),
        "candidate_ids": cand[:18] or None,
        "ask_again": _bool(p.get("ask_again")),
        "previous_winner_id": _clean(p.get("previous_winner_id"), 80) or None,
    }

def preflight(profile):
    if not profile["interests"]:
        return {"code": "ERR_MISSING_INTERESTS",
                "question": "What is one thing they genuinely enjoy? Santa needs at least one interest before spending any AI call."}
    if profile["budget"] is None or profile["budget"] <= 0:
        return {"code": "ERR_MISSING_BUDGET",
                "question": "What is your maximum budget in USD? Santa will not guess your money."}
    return None

def _norm(s): return " ".join(re.sub(r"[^a-z0-9 ]", " ", str(s).lower()).split())
def _tokens(s): return set(_norm(s).split())

def retrieval_score(item, profile):
    interests = set(profile["interests"])
    tags = set(item["tags"]) | set(item["categories"])
    score = 10 * len(interests & tags)
    name_tokens = _tokens(item["name"])
    for i in interests:
        if _tokens(i) & name_tokens: score += 3
    return score

def retrieve(profile, limit=18):
    ranked = sorted(ITEMS, key=lambda i: (-retrieval_score(i, profile), i["price_high"], i["id"]))
    return ranked[:limit]

def _duplicate(item, profile):
    aliases = {_norm(a) for a in item["aliases"]} | {_norm(item["name"])}
    for owned in profile["already_owns"]:
        o = _norm(owned)
        if not o: continue
        if o in aliases:
            return owned, f"already owns '{owned}', which matches this item's alias/category"
        # category-level match only for exact single-category equality, never substring:
        # owning a "fishing rod" must not veto a "rod holder" accessory.
        if o in {_norm(c) for c in item["categories"]} and len(item["categories"]) == 1:
            return owned, f"already owns '{owned}' in the same category"
    return None

def gate(item, profile):
    rules = []
    def add(code, status, detail, unblock=None):
        rules.append({"code": code, "status": status, "detail": detail, "unblock": unblock})
    budget = profile["budget"]
    if item["price_high"] > budget:
        add("BUDGET_EXCEEDED", "FAIL",
            f"Estimated high price ${item['price_high']} exceeds budget ${budget:g} (catalog estimate range ${item['price_low']}-${item['price_high']}).",
            f"+${item['price_high'] - budget:g} budget")
    else:
        add("BUDGET_EXCEEDED", "PASS", f"Estimated range ${item['price_low']}-${item['price_high']} fits ${budget:g} at the high estimate.")
    dup = _duplicate(item, profile)
    if dup:
        add("DUPLICATE_OWNED", "FAIL", f"Duplicate: recipient {dup[1]}.", "choose a non-duplicate gift")
    else:
        add("DUPLICATE_OWNED", "PASS", "No alias/category match with already-owned items.")
    # Safety
    safety_fail = None
    if profile["scent_sensitive"] and item["scent"] == "scented":
        safety_fail = ("Scented item conflicts with scent-sensitive recipient.", "swap to an unscented variant")
    elif profile["no_alcohol"] and item["alcohol"]:
        safety_fail = ("Alcohol gift conflicts with no-alcohol rule.", "choose a non-alcohol gift")
    else:
        for d in profile["dislikes"]:
            hay = _tokens(item["name"]) | set(item["tags"]) | set(item["categories"])
            nd = _norm(d)
            if nd and ((_tokens(d) and _tokens(d) <= hay) or nd in {_norm(a) for a in item["aliases"] if _norm(a)}):
                safety_fail = (f"Matches stated dislike '{d}'.", f"remove the '{d}' conflict")
                break
    if safety_fail:
        add("SAFETY_CONFLICT", "FAIL", safety_fail[0], safety_fail[1])
    else:
        add("SAFETY_CONFLICT", "PASS", "No known scent/alcohol/dislike conflict in catalog data.")
    if profile["space"] == "small" and item["size"] == "large":
        add("SPACE_CONFLICT", "FAIL", "Large item conflicts with small living space.", "choose a small/medium item or confirm more space")
    else:
        add("SPACE_CONFLICT", "PASS", f"Size '{item['size']}' fits stated space.")
    if item["subscription"] and profile["no_subscription"]:
        add("SUBSCRIPTION_TRAP", "FAIL", "Recurring subscription cost; recipient rule says no subscriptions.", "choose a one-time gift")
    elif item["subscription"]:
        add("SUBSCRIPTION_TRAP", "UNKNOWN", "Recurring subscription cost — confirm the recipient wants an ongoing plan.", "confirm subscription is welcome")
    else:
        add("SUBSCRIPTION_TRAP", "PASS", "One-time gift, no recurring cost in catalog data.")
    need = profile["need_by_days"]
    if need is not None and item["delivery_days_high"] > need:
        add("DELIVERY_LATE", "FAIL",
            f"Catalog delivery estimate up to {item['delivery_days_high']} days exceeds need-by {need} days (estimate, not a merchant promise).",
            f"need-by +{item['delivery_days_high'] - need} days")
    else:
        add("DELIVERY_LATE", "PASS", "Catalog delivery estimate fits the deadline (estimate only).")
    if profile["scent_sensitive"] and item["scent"] == "unknown":
        add("UNKNOWN_CRITICAL_FACT", "UNKNOWN",
            "Scent is unknown in catalog data and recipient is scent-sensitive, so this cannot win until confirmed unscented.",
            "confirm it is unscented")
    else:
        add("UNKNOWN_CRITICAL_FACT", "PASS", "No unknown critical fact for the stated constraints.")
    if any(r["status"] == "FAIL" for r in rules): status = "VETOED"
    elif any(r["status"] == "UNKNOWN" for r in rules): status = "NEEDS_VERIFICATION"
    else: status = "ELIGIBLE"
    unblocks = [r["unblock"] for r in rules if r["status"] != "PASS" and r["unblock"]]
    return {"status": status, "rules": rules,
            "unblock_delta": unblocks[0] if unblocks else None,
            "blocked_reasons": [r["detail"] for r in rules if r["status"] != "PASS"]}

def score(item, profile):
    fit = min(10, retrieval_score(item, profile) / 2) if profile["interests"] else 5
    t = item["traits"]
    elf = {k: round(0.55 * t[k] + 0.30 * fit + 0.15 * item["retention"]["jun"], 2)
           for k in ("practical", "sentimental", "chaotic")}
    total = round(0.35 * elf["practical"] + 0.35 * elf["sentimental"] + 0.30 * elf["chaotic"], 2)
    return {"fit": round(fit, 2), "elf_scores": elf, "total": total}

CLAIM_FIELDS = {"WITHIN_BUDGET": "price_high", "SCENT_FREE": "scent",
                "MATCHES_INTEREST": "tags", "SMALL_SIZE": "size",
                "NO_SUBSCRIPTION": "subscription", "FAST_DELIVERY": "delivery_days_high"}

def validate_claims(claims, profile):
    checked = []
    if not isinstance(claims, list): claims = []
    for c in claims[:50]:
        if not isinstance(c, dict): c = {}
        gift = BY_ID.get(c.get("gift_id"))
        ctype, field = c.get("claim_type"), c.get("evidence_field")
        ok, why = False, ""
        if gift is None: why = "gift_id not in catalog"
        elif ctype not in CLAIM_FIELDS: why = "unknown claim_type"
        elif field != CLAIM_FIELDS[ctype] or field not in gift: why = "evidence field does not match claim"
        elif ctype == "WITHIN_BUDGET": ok = profile.get("budget") is not None and gift["price_high"] <= profile["budget"]; why = f"price_high={gift['price_high']} vs budget={profile.get('budget')}"
        elif ctype == "SCENT_FREE": ok = gift["scent"] == "none"; why = f"scent={gift['scent']}"
        elif ctype == "MATCHES_INTEREST": ok = bool(set(profile["interests"]) & set(gift["tags"])); why = f"tags={gift['tags']}"
        elif ctype == "SMALL_SIZE": ok = gift["size"] == "small"; why = f"size={gift['size']}"
        elif ctype == "NO_SUBSCRIPTION": ok = not gift["subscription"]; why = f"subscription={gift['subscription']}"
        elif ctype == "FAST_DELIVERY":
            ok = profile["need_by_days"] is not None and gift["delivery_days_high"] <= profile["need_by_days"]
            why = f"delivery_days_high={gift['delivery_days_high']}"
        checked.append({**c, "verified": bool(ok), "evidence": why,
                        "status": "verified" if ok else "struck",
                        "code": None if ok else "ERR_EVIDENCE_INVALID"})
    return {"claims": checked, "checked": len(checked),
            "verified": sum(c["verified"] for c in checked),
            "struck": sum(not c["verified"] for c in checked)}

ELF_META = {
    "practical": ("Practical Elf", "usefulness, durability and value"),
    "sentimental": ("Sentimental Elf", "personal meaning and recipient fit"),
    "chaotic": ("Chaotic Elf", "surprise and delight, without breaking rules"),
}

def elf_debate(eligible, profile, ai_text=None):
    """eligible: list of candidate dicts. Returns debate + claims."""
    debate, claims = [], []
    if not eligible: return debate, claims
    for key, (name, criterion) in ELF_META.items():
        ranked = sorted(eligible, key=lambda c: (-c["score"]["elf_scores"][key], c["item"]["id"]))
        pick, weakest = ranked[0], ranked[-1]
        item = pick["item"]
        text = (ai_text or {}).get(key)
        argument = text.get("argument") if isinstance(text, dict) else None
        objection = text.get("objection") if isinstance(text, dict) else None
        if not argument:
            argument = (f"I champion the {item['name']} for {criterion}: it passed every gate, "
                        f"fits {', '.join(profile['interests'])}, and its estimated ${item['price_low']}-${item['price_high']} range respects the budget.")
        if not objection:
            objection = (f"My objection: the {weakest['item']['name']} is weaker on {criterion} "
                         f"({weakest['score']['elf_scores'][key]}/10 in my scoring), so Santa should not pick it over the {item['name']}.")
        debate.append({"elf": key, "name": name, "criterion": criterion,
                       "pick_id": item["id"], "pick_name": item["name"],
                       "argument": argument, "objection": objection})
        claims.append({"claim_type": "WITHIN_BUDGET", "gift_id": item["id"], "evidence_field": "price_high", "by": name})
        claims.append({"claim_type": "MATCHES_INTEREST", "gift_id": item["id"], "evidence_field": "tags", "by": name})
        if item["scent"] == "none":
            claims.append({"claim_type": "SCENT_FREE", "gift_id": item["id"], "evidence_field": "scent", "by": name})
    return debate, claims

def worlds_and_regret(eligible, profile):
    if not profile["ambiguous_clue"] or len(eligible) < 2: return None
    clue = profile["ambiguous_clue"]
    worlds = [
        {"id": "A", "label": "Practical interpretation", "cites": clue,
         "description": f"Reading '{clue}' as: they want something useful they will actually use."},
        {"id": "B", "label": "Sentimental interpretation", "cites": clue,
         "description": f"Reading '{clue}' as: they want something meaningful and memorable."},
    ]
    util = {}
    for c in eligible:
        e = c["score"]["elf_scores"]
        util[c["item"]["id"]] = {"A": round(0.7 * e["practical"] + 0.3 * e["chaotic"], 2),
                                 "B": round(0.7 * e["sentimental"] + 0.3 * e["chaotic"], 2)}
    best = {w: max(u[w] for u in util.values()) for w in "AB"}
    rows = []
    for c in eligible:
        u = util[c["item"]["id"]]
        regret = {w: round(best[w] - u[w], 2) for w in "AB"}
        rows.append({"gift_id": c["item"]["id"], "gift_name": c["item"]["name"],
                     "utility": u, "regret": regret, "max_regret": max(regret.values())})
    rows.sort(key=lambda r: (r["max_regret"], r["gift_id"]))
    world_winners = {w: max(util, key=lambda g: util[g][w]) for w in "AB"}
    flip = None
    if world_winners["A"] != world_winners["B"]:
        flip = {"question": f"Santa asks one question instead of guessing: does '{clue}' mean practical use, or meaningful and memorable?",
                "options": ["Practical use", "Meaningful and memorable"],
                "world_winners": world_winners}
    return {"worlds": worlds, "rows": rows, "minimax_winner_id": rows[0]["gift_id"],
            "sentence": "Santa picks the gift that hurts least if our guess about the recipient is wrong.",
            "flip_question": flip}

def _candidate(item, profile):
    g = gate(item, profile)
    return {"item": item, "gate": g, "status": g["status"],
            "score": score(item, profile) if g["status"] == "ELIGIBLE" else None}

def decide(raw_profile, ai_result=None):
    profile = normalize_profile(raw_profile)
    base = {"profile": profile, "catalog_version": CATALOG_VERSION,
            "mode": "demo-seed" if profile["demo_seed"] else "catalog-only"}
    refusal = preflight(profile)
    if refusal:
        return {**base, "outcome": "preflight_refusal", "refusal": refusal,
                "candidates": [], "winner": None, "ai_called": False}
    if profile["demo_seed"] and not profile["candidate_ids"]:
        ids = list(DEMO_CANDIDATES)
    elif profile["candidate_ids"]:
        ids = [i for i in profile["candidate_ids"] if i in BY_ID]
    elif ai_result and ai_result.get("shortlist_ids"):
        ids = [i for i in ai_result["shortlist_ids"] if i in BY_ID][:9]
        if ids: base["mode"] = "live-ai"
    else:
        ids = [i["id"] for i in retrieve(profile, 9)]
    candidates = [_candidate(BY_ID[i], profile) for i in ids]
    pool_expanded = False
    if not any(c["status"] == "ELIGIBLE" for c in candidates):
        extra = [i for i in retrieve(profile, 18) if i["id"] not in ids]
        if extra:
            pool_expanded = True
            candidates += [_candidate(i, profile) for i in extra[:9]]
            ids = [c["item"]["id"] for c in candidates]
    eligible = [c for c in candidates if c["status"] == "ELIGIBLE"]
    eligible.sort(key=lambda c: (-c["score"]["total"], c["item"]["id"]))
    ai_text = (ai_result or {}).get("elf_text") if base["mode"] == "live-ai" else None
    debate, claims = elf_debate(eligible, profile, ai_text)
    if ai_result and ai_result.get("claims"):
        claims = claims + (ai_result["claims"][:50] if isinstance(ai_result["claims"], list) else [])
    evidence = validate_claims(claims, profile)
    regret = worlds_and_regret(eligible, profile)
    winner = runner = None
    if eligible:
        winner_id = regret["minimax_winner_id"] if regret else eligible[0]["item"]["id"]
        winner = next(c for c in eligible if c["item"]["id"] == winner_id)
        others = [c for c in eligible if c["item"]["id"] != winner_id]
        runner = others[0] if others else None
    outcome = "winner" if winner else "refusal"
    relaxations = []
    if not winner:
        budget_blocked = [c for c in candidates if any(r["code"] == "BUDGET_EXCEEDED" and r["status"] == "FAIL" for r in c["gate"]["rules"])]
        if budget_blocked:
            relaxations.append(f"Increase budget to ${min(c['item']['price_high'] for c in budget_blocked)}")
        if profile["need_by_days"] is not None:
            relaxations.append("Extend the need-by deadline")
        if profile["space"] == "small":
            relaxations.append("Confirm more storage space")
        relaxations.append("Safety rules (allergy/scent/alcohol) are never relaxed automatically")
    reason = None
    if winner:
        w = winner["item"]
        reason = (f"Santa picks the {w['name']}: it passed every gate, fits "
                  f"{', '.join(profile['interests'])}, and its estimated ${w['price_low']}-${w['price_high']} "
                  f"range stays inside the ${profile['budget']:g} budget.")
        if regret: reason += " " + regret["sentence"]
    canonical = json.dumps({"profile": {k: profile[k] for k in
        ("recipient","interests","budget","already_owns","dislikes","scent_sensitive",
         "no_alcohol","no_subscription","space","need_by_days","ambiguous_clue")},
        "candidate_ids": ids, "winner_id": winner["item"]["id"] if winner else None,
        "catalog_version": CATALOG_VERSION}, sort_keys=True)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    receipt = {
        "winner_id": winner["item"]["id"] if winner else None,
        "winner_name": winner["item"]["name"] if winner else None,
        "runner_up_id": runner["item"]["id"] if runner else None,
        "runner_up_name": runner["item"]["name"] if runner else None,
        "short_reason": reason,
        "input_evidence": {k: profile[k] for k in ("recipient","interests","budget","already_owns","dislikes","scent_sensitive","space","need_by_days")},
        "catalog_record": winner["item"] if winner else None,
        "rule_results": [{"gift_id": c["item"]["id"], "gift_name": c["item"]["name"],
                          "status": c["status"], "rules": c["gate"]["rules"],
                          "blocked_reasons": c["gate"]["blocked_reasons"],
                          "unblock_delta": c["gate"]["unblock_delta"]} for c in candidates],
        "uncertainty": [r for c in candidates for r in c["gate"]["blocked_reasons"]
                        if c["status"] == "NEEDS_VERIFICATION"],
        "evidence": evidence, "catalog_version": CATALOG_VERSION,
        "demo_seed": "demo-fishing-dad-40" if profile["demo_seed"] else None,
        "input_hash": digest, "replay_token": digest[:16],
        "wording": "Verified against the supplied catalog and declared rules only. Catalog facts are catalog-provided estimates, not independently verified manufacturer claims, live prices or availability.",
    }
    return {**base, "outcome": outcome, "ai_called": base["mode"] == "live-ai",
            "candidate_ids": ids, "pool_expanded": pool_expanded,
            "candidates": candidates, "eligible_count": len(eligible),
            "debate": debate, "evidence": evidence, "regret": regret,
            "winner": winner, "runner_up": runner, "short_reason": reason,
            "relaxations": relaxations, "receipt": receipt,
            "trace": f"{len(candidates)} candidates -> {len(eligible)} eligible -> {1 if winner else 0} winner",
            "ask_again_changed": (winner["item"]["id"] != profile["previous_winner_id"])
                if profile["ask_again"] and winner and profile["previous_winner_id"] else None}

def replay(raw_profile, expected_hash=None, expected_winner_id=None):
    if not isinstance(raw_profile, dict): raw_profile = {}
    result = decide({**raw_profile, "candidate_ids": raw_profile.get("candidate_ids")})
    winner_id = result["winner"]["item"]["id"] if result["winner"] else None
    receipt = result.get("receipt") or {}
    return {"winner_id": winner_id, "input_hash": receipt.get("input_hash"),
            "replay_token": receipt.get("replay_token"),
            "matches_hash": expected_hash in (None, receipt.get("input_hash")),
            "matches_winner": expected_winner_id in (None, winner_id),
            "deterministic": True}
