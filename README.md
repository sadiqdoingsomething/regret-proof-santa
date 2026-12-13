# Regret-Proof Santa — Santa's Workshop Gift Finder

**Team:** North Pole Audit Department (solo: Md. Ahnaf Sadiq)
**Tagline:** Three elves argue. Santa shows the proof.
**Live app:** https://regret-proof-santa.onrender.com
**Demo video:** https://youtu.be/EZ4biaxxxeI

Other gift finders generate ideas. Regret-Proof Santa tries to kill bad ones
first: three elves debate only gifts that pass deterministic budget, duplicate
and safety gates, and Santa's final pick comes with a replayable proof receipt
showing why it passed and why the others failed.

## How it works

1. **Pre-flight gate** — missing interests/budget refuses before any AI call,
   with one surgical question (`ERR_MISSING_*`).
2. **Catalog-grounded candidates** — Gemini (live mode) shortlists only IDs
   from the 48-item catalog and writes elf arguments; invented IDs are
   rejected in code. Without a key or on AI failure, the app runs in clearly
   labelled **Catalog-only mode — AI debate unavailable**. It never fakes AI.
3. **Gate, then score** — deterministic rules with codes (`BUDGET_EXCEEDED`,
   `DUPLICATE_OWNED`, `SAFETY_CONFLICT`, `SPACE_CONFLICT`,
   `SUBSCRIPTION_TRAP`, `DELIVERY_LATE`, `UNKNOWN_CRITICAL_FACT`) produce
   ELIGIBLE / VETOED / NEEDS_VERIFICATION. Score never rescues a vetoed gift.
   Zero eligible triggers one pool expansion with constraints unchanged, then
   an honest Santa refusal with non-safety relaxation options.
4. **Elf debate** — Practical, Sentimental and Chaotic elves evaluate the
   same eligible candidates with distinct criteria, one argument and one
   objection each. Every structured claim is evidence-validated against
   catalog fields; invalid claims are struck and counted.
5. **Santa Proof Receipt** — winner, runner-up, short reason, rule results
   for every candidate, uncertainty, evidence counts, catalog version, demo
   seed, input hash and a Replay button that must reproduce the same decision.
   Optional: two recipient worlds from an ambiguous clue with a small regret
   table and minimax pick ("Santa picks the gift that hurts least if our
   guess about the recipient is wrong"), budget what-if slider that reruns
   the real gate, timeline scrubber, exact **Ask the elves again** button
   (same candidate set), saved gift list (localStorage), Christmas styling.

## Honest limitations

- Catalog items are generic gift types with estimated price ranges — not real
  products, brands, live prices, stock or delivery promises.
- Decisions are verified against the supplied catalog and declared rules only.
  Catalog facts are catalog-provided, not independently verified manufacturer
  claims. Unknown critical facts (e.g. scent) block a gift from winning.
- Timeline/regret views are qualitative perspectives, not predictions.
- Live AI mode needs `GEMINI_API_KEY` in the server environment only. Live
  Gemini mode was verified on the deployed app; it can be slow, so failures
  fall back to labelled catalog-only mode. Demo-seed mode is deterministic.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --port 8000
# open http://localhost:8000
```

Optional live AI: `GEMINI_API_KEY=... .venv/bin/uvicorn app.main:app --port 8000`
(never commit a key; on Render set it in the service Environment tab).

## Tests

35 unit/hardening tests, plus fuzz, concurrency and crash-hunting rounds
(thousands of hostile cases, zero server errors, winner always eligible and
within budget).

```bash
python3 -m unittest discover -s tests -v
```

## API

- `GET /health`, `GET /api/catalog`, `GET /api/demo-profile`
- `POST /api/decide` — profile JSON → candidates, debate, receipt
- `POST /api/replay` — `{profile, expected_hash, expected_winner_id}`

## 3-minute demo script

1. Load Demo: fishing dad, $40, owns a rod, scent-sensitive, small space, 3 days.
2. Veto wall: scented lure VETOED (safety), rod VETOED (duplicate), premium
   reel VETOED (budget, unblock +$15), fishing journal NEEDS VERIFICATION
   (unknown scent cannot win), compact outdoor notebook ELIGIBLE.
3. Elves argue over survivors; Santa picks the notebook with proof receipt.
4. Budget slider to $55: reel's budget rule flips FAIL→PASS, other rules unchanged.
5. Replay: same winner, same hash. "Even three elves cannot overrule the
   rules of the workshop."

## One thing learned about AI

AI is good at proposing and arguing, but it should never enforce its own
rules — deterministic code must gate budget and safety, and every AI claim
needs evidence that code can check.
