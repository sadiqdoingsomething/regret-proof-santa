import math, sys, pathlib, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app.engine import decide, replay, normalize_profile, validate_claims, DEMO_PROFILE

class TestHardening(unittest.TestCase):
    def test_nonfinite_and_huge_budget_preflight(self):
        for b in (math.nan, math.inf, -math.inf, 1e308, True, "abc", [40], {"x": 1}):
            r = decide({"interests": ["fishing"], "budget": b})
            self.assertEqual(r["outcome"], "preflight_refusal", b)
    def test_type_abuse_no_crash(self):
        r = decide({"recipient": {"x": 1}, "interests": [[["fishing"]], None, 123],
                    "budget": 40, "already_owns": [{"a": 1}], "space": "x" * 5000,
                    "need_by_days": 10**30, "scent_sensitive": "false"})
        self.assertIn(r["outcome"], ("winner", "refusal"))
        self.assertEqual(r["profile"]["recipient"], "Someone")
        self.assertFalse(r["profile"]["scent_sensitive"])
        self.assertEqual(r["profile"]["space"], "any")
        self.assertIsNone(r["profile"]["need_by_days"])
    def test_replay_type_abuse(self):
        for bad in (None, "abc", [1, 2], 42):
            out = replay(bad)
            self.assertIn("winner_id", out)
    def test_duplicate_candidates_deduped(self):
        r = decide({"interests": ["fishing"], "budget": 40,
                    "candidate_ids": ["compact-outdoor-notebook"] * 5})
        self.assertEqual(r["candidate_ids"], ["compact-outdoor-notebook"])
    def test_punctuation_owned_no_false_duplicate(self):
        r = decide({"interests": ["fishing"], "budget": 40, "already_owns": ["!!!"],
                    "dislikes": ["!!!"], "candidate_ids": ["compact-outdoor-notebook"]})
        self.assertEqual(r["winner"]["item"]["id"], "compact-outdoor-notebook")
    def test_validate_claims_abuse(self):
        p = normalize_profile({"interests": ["fishing"], "budget": 40})
        out = validate_claims([None, "x", {"claim_type": "WITHIN_BUDGET"}], p)
        self.assertEqual(out["checked"], 3); self.assertEqual(out["struck"], 3)
        self.assertEqual(validate_claims("nope", p)["checked"], 0)
    def test_winner_invariants_sweep(self):
        for budget in (1, 10, 19.99, 20, 35, 40, 55, 100, 10000):
            for interest in ("fishing", "cooking", "মাছ", "🎣", "unknown-xyz"):
                r = decide({"interests": [interest], "budget": budget,
                            "scent_sensitive": True, "no_alcohol": True, "space": "small"})
                if r["winner"]:
                    self.assertEqual(r["winner"]["status"], "ELIGIBLE")
                    self.assertLessEqual(r["winner"]["item"]["price_high"], budget)
    def test_determinism(self):
        a, b = decide(DEMO_PROFILE), decide(DEMO_PROFILE)
        self.assertEqual(a["receipt"]["input_hash"], b["receipt"]["input_hash"])
        self.assertEqual(a["winner"]["item"]["id"], b["winner"]["item"]["id"])

if __name__ == "__main__":
    unittest.main()

class TestRateLimitHardening(unittest.TestCase):
    def test_rotating_client_hosts_hit_global_cap(self):
        from types import SimpleNamespace
        from app import main
        main._hits.clear(); main._global_hits.clear()
        limited_at = None
        for i in range(400):
            req = SimpleNamespace(client=SimpleNamespace(host=f"10.0.{i // 250}.{i % 250}"))
            if main.rate_limited(req):
                limited_at = i; break
        self.assertIsNotNone(limited_at)
        self.assertLessEqual(limited_at, 301)
        main._hits.clear(); main._global_hits.clear()
