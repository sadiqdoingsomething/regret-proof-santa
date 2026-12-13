import sys, pathlib, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app.engine import decide, replay, gate, validate_claims, normalize_profile, DEMO_PROFILE
from app.catalog import BY_ID, ITEMS

def prof(**kw):
    base = {"recipient": "Test", "interests": ["fishing"], "budget": 40}
    base.update(kw); return base

class TestEngine(unittest.TestCase):
    def test_catalog_48(self): self.assertEqual(len(ITEMS), 48)
    def test_preflight_missing_budget(self):
        r = decide({"interests": ["fishing"]})
        self.assertEqual(r["outcome"], "preflight_refusal")
        self.assertEqual(r["refusal"]["code"], "ERR_MISSING_BUDGET")
        self.assertFalse(r["ai_called"])
    def test_preflight_missing_interests(self):
        r = decide({"budget": 40})
        self.assertEqual(r["refusal"]["code"], "ERR_MISSING_INTERESTS")
    def test_budget_at_limit_passes(self):
        g = gate(BY_ID["fishing-experience-voucher"], normalize_profile(prof(budget=40)))
        self.assertNotIn("BUDGET_EXCEEDED", [r["code"] for r in g["rules"] if r["status"] == "FAIL"])
    def test_budget_above_vetoed(self):
        g = gate(BY_ID["premium-fishing-reel"], normalize_profile(prof(budget=40)))
        self.assertEqual(g["status"], "VETOED")
        self.assertIn("+$15 budget", g["unblock_delta"])
    def test_duplicate_alias(self):
        g = gate(BY_ID["fishing-rod"], normalize_profile(prof(already_owns=["spinning rod"])))
        self.assertIn("DUPLICATE_OWNED", [r["code"] for r in g["rules"] if r["status"] == "FAIL"])
    def test_rod_holder_not_duplicate(self):
        g = gate(BY_ID["fishing-rod-holder"], normalize_profile(prof(already_owns=["fishing rod"], need_by_days=3)))
        self.assertEqual(g["status"], "ELIGIBLE")
    def test_scent_safety_veto(self):
        g = gate(BY_ID["scented-lure-kit"], normalize_profile(prof(scent_sensitive=True)))
        self.assertEqual(g["status"], "VETOED")
    def test_unknown_scent_blocks(self):
        g = gate(BY_ID["fishing-journal"], normalize_profile(prof(scent_sensitive=True)))
        self.assertEqual(g["status"], "NEEDS_VERIFICATION")
    def test_space_conflict(self):
        g = gate(BY_ID["fishing-rod"], normalize_profile(prof(space="small")))
        self.assertIn("SPACE_CONFLICT", [r["code"] for r in g["rules"] if r["status"] == "FAIL"])
    def test_subscription_trap(self):
        g = gate(BY_ID["music-streaming-subscription"], normalize_profile(prof(interests=["music"])))
        self.assertEqual(g["status"], "VETOED")
    def test_delivery_late(self):
        g = gate(BY_ID["retro-game-console"], normalize_profile(prof(interests=["gaming"], budget=60, need_by_days=2)))
        self.assertIn("DELIVERY_LATE", [r["code"] for r in g["rules"] if r["status"] == "FAIL"])
    def test_alcohol_veto(self):
        g = gate(BY_ID["wine-gift-set"], normalize_profile(prof(interests=["wine"], no_alcohol=True)))
        self.assertEqual(g["status"], "VETOED")
    def test_dislike_veto(self):
        g = gate(BY_ID["scented-candle"], normalize_profile(prof(interests=["home"], dislikes=["candle"])))
        self.assertEqual(g["status"], "VETOED")
    def test_demo_fixture_exact(self):
        r = decide(DEMO_PROFILE)
        by = {c["item"]["id"]: c["status"] for c in r["candidates"]}
        self.assertEqual(by["scented-lure-kit"], "VETOED")
        self.assertEqual(by["fishing-rod"], "VETOED")
        self.assertEqual(by["premium-fishing-reel"], "VETOED")
        self.assertEqual(by["fishing-journal"], "NEEDS_VERIFICATION")
        self.assertEqual(by["compact-outdoor-notebook"], "ELIGIBLE")
        self.assertEqual(r["winner"]["item"]["id"], "compact-outdoor-notebook")
        self.assertEqual(r["mode"], "demo-seed")
    def test_evidence_valid_and_invalid(self):
        p = normalize_profile(prof(scent_sensitive=True))
        out = validate_claims([
            {"claim_type": "WITHIN_BUDGET", "gift_id": "compact-outdoor-notebook", "evidence_field": "price_high"},
            {"claim_type": "SCENT_FREE", "gift_id": "scented-lure-kit", "evidence_field": "scent"},
            {"claim_type": "WITHIN_BUDGET", "gift_id": "invented-id", "evidence_field": "price_high"},
        ], p)
        self.assertEqual((out["checked"], out["verified"], out["struck"]), (3, 1, 2))
    def test_replay_determinism(self):
        r = decide(DEMO_PROFILE)
        rep = replay(DEMO_PROFILE, r["receipt"]["input_hash"], r["receipt"]["winner_id"])
        self.assertTrue(rep["matches_hash"] and rep["matches_winner"])
    def test_zero_survivor_expansion_and_refusal(self):
        r = decide(prof(budget=5, candidate_ids=["premium-fishing-reel"]))
        self.assertTrue(r["pool_expanded"])
        self.assertEqual(r["outcome"], "refusal")
        self.assertTrue(r["relaxations"])
    def test_ask_again_same_candidates(self):
        r1 = decide(DEMO_PROFILE)
        r2 = decide({**DEMO_PROFILE, "candidate_ids": r1["candidate_ids"],
                     "ask_again": True, "previous_winner_id": r1["receipt"]["winner_id"]})
        self.assertEqual(r1["candidate_ids"], r2["candidate_ids"])
        self.assertFalse(r2["ask_again_changed"])
    def test_budget_monotonicity(self):
        item = BY_ID["premium-fishing-reel"]
        low = gate(item, normalize_profile(prof(budget=40)))["status"]
        high = gate(item, normalize_profile(prof(budget=55, space="any")))["status"]
        self.assertEqual(low, "VETOED"); self.assertEqual(high, "ELIGIBLE")
    def test_basic_path_interests_budget_only(self):
        r = decide({"interests": ["reading"], "budget": 30})
        self.assertEqual(r["outcome"], "winner")
        self.assertEqual(r["mode"], "catalog-only")
    def test_elves_same_eligible_set(self):
        r = decide(DEMO_PROFILE)
        eligible = {c["item"]["id"] for c in r["candidates"] if c["status"] == "ELIGIBLE"}
        self.assertEqual(len(r["debate"]), 3)
        for e in r["debate"]: self.assertIn(e["pick_id"], eligible)
    def test_worlds_regret_and_flip_shape(self):
        r = decide({**DEMO_PROFILE, "ambiguous_clue": "loves fishing but little free time"})
        self.assertIsNotNone(r["regret"])
        self.assertIn("hurts least", r["regret"]["sentence"])
        self.assertTrue(r["regret"]["rows"])
    def test_winner_never_vetoed(self):
        for interest in ["fishing", "cooking", "music", "gaming", "art", "coffee"]:
            r = decide(prof(interests=[interest], budget=35, scent_sensitive=True))
            if r["winner"]: self.assertEqual(r["winner"]["status"], "ELIGIBLE")
    def test_receipt_wording_honest(self):
        r = decide(DEMO_PROFILE)
        self.assertIn("not independently verified", r["receipt"]["wording"])
    def test_invented_candidate_ids_rejected(self):
        r = decide(prof(candidate_ids=["nope-1", "compact-outdoor-notebook"]))
        self.assertEqual(r["candidate_ids"], ["compact-outdoor-notebook"])

if __name__ == "__main__":
    unittest.main()
