"""Live-model smoke test: one real request through the whole workflow with OpenAI, under a hard spending cap.

It spends money, so it refuses to run unless every one of these holds:
  * LLM_PROVIDER=openai and OPENAI_API_KEY are set (the key is never printed or written anywhere);
  * --allow-spend is passed;
  * --max-usd is passed, and the projected cost of the run is below it.

The projection comes from first running the same request with the free mock provider, measuring its tokens and
pricing them at the configured model's rate, times a safety factor for retries. The live run then uses --max-usd as
the user's daily cost budget, so the API refuses further work once it is reached.

    LLM_PROVIDER=openai OPENAI_API_KEY=... OPENAI_MODEL=gpt-4.1-mini \\
        uv run python -m evals.live_smoke --allow-spend --max-usd 0.25

Writes evals/reports/live-smoke.md and .json. Embeddings stay on the free hash model unless EMBEDDING_PROVIDER says
otherwise. Uses the eval database (copilot_eval), which it clears first.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from typing import Any

from copilot_api import aio
from copilot_api.llm.pricing import PRICES_PER_M

from evals.run_evals import (
    API_DIR,
    EVAL_DB,
    REPORTS,
    app_client,
    decide,
    eval_settings,
    login,
    pending,
    projects,
    start,
)

REQUEST = ("I visited Goa with my friends. Help me create a seven-slide Instagram carousel using my photos. "
           "I want a relaxed travel-diary aesthetic.")
SAFETY_FACTOR = 3.0  # each structured call may be retried up to twice after a validation failure


async def trace(c, run_id: str) -> dict[str, Any]:
    return (await c.get(f"/api/v1/runs/{run_id}/trace")).json()


async def journey(settings) -> dict[str, Any]:
    """Request → proposal → approve → mock draft. Returns the run's status and every model call it made."""
    async with app_client(settings) as c:
        await login(c)
        _, run, ms = await start(c, REQUEST)
        out: dict[str, Any] = {"status_after_request": run["status"], "request_ms": round(ms)}
        approvals = await pending(c)
        if run["status"] == "awaiting_approval" and approvals:
            r = await decide(c, approvals[0], "approve")
            out["approve_http"] = r.status_code
            for _ in range(600):
                if not c.deps.runner.tasks:  # type: ignore[attr-defined]
                    break
                await asyncio.sleep(0.1)
            out["status_final"] = (await c.get(f"/api/v1/runs/{run['id']}")).json()["status"]
            out["drafts_created"] = len(await projects(c))
        tr = await trace(c, run["id"])
        out["llm_calls"] = tr["llm_calls"]
        out["input_tokens"] = sum(x["input_tokens"] for x in tr["llm_calls"])
        out["output_tokens"] = sum(x["output_tokens"] for x in tr["llm_calls"])
        out["cost_usd"] = round(sum(x["cost_usd"] for x in tr["llm_calls"]), 6)
        return out


def render(report: dict[str, Any]) -> str:
    live = report["live"]
    lines = [
        "# Live-model smoke test", "",
        f"Generated {report['generated_at']} · model `{report['model']}` · cap ${report['max_usd']:.2f}", "",
        f"* Projected cost (mock tokens × {SAFETY_FACTOR}): ${report['projected_usd']:.4f}",
        f"* Status after the request: `{live['status_after_request']}`; final status: "
        f"`{live.get('status_final', 'n/a')}`; drafts created: {live.get('drafts_created', 0)}",
        f"* Tokens: {live['input_tokens']} in, {live['output_tokens']} out · estimated cost ${live['cost_usd']:.4f}",
        f"* Request to proposal: {live['request_ms']} ms", "",
        "| Task | Status | Attempts | Tokens in | Tokens out | Cost (USD) | Latency (ms) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    lines += [f"| {x['task']} | {x['status']} | {x['attempts']} | {x['input_tokens']} | {x['output_tokens']} | "
              f"{x['cost_usd']:.5f} | {x['latency_ms']} |" for x in live["llm_calls"]]
    lines += ["", "Costs are estimates from `llm/pricing.py`, not the provider's bill."]
    return "\n".join(lines) + "\n"


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--allow-spend", action="store_true", help="required: this run calls a paid API")
    ap.add_argument("--max-usd", type=float, help="required: hard cap for this run, in US dollars")
    args = ap.parse_args()

    live_settings = eval_settings()
    if live_settings.llm_provider != "openai":
        print("Set LLM_PROVIDER=openai (and OPENAI_API_KEY) to run the live smoke test.", file=sys.stderr)
        return 2
    if not args.allow_spend or args.max_usd is None or args.max_usd <= 0:
        print("This run calls a paid API. Pass --allow-spend and --max-usd <dollars> to confirm the budget.",
              file=sys.stderr)
        return 2
    model = live_settings.openai_model
    pin, pout = PRICES_PER_M[model]  # Settings already refuses a model without a price

    env = {**os.environ, "DATABASE_URL": EVAL_DB}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_DIR, env=env, check=True,
                   capture_output=True)

    dry = await journey(eval_settings(llm_provider="mock", embedding_provider="hash"))
    projected = (dry["input_tokens"] * pin + dry["output_tokens"] * pout) / 1e6 * SAFETY_FACTOR
    print(f"Projected cost with {model}: ${projected:.4f} (cap ${args.max_usd:.2f})")
    if projected > args.max_usd:
        print("Projected cost is above --max-usd. Nothing was sent to the paid API.", file=sys.stderr)
        return 3

    live = await journey(eval_settings(daily_cost_budget_usd_per_user=args.max_usd))
    report = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "model": model,
              "max_usd": args.max_usd, "projected_usd": round(projected, 6), "mock_dry_run": dry, "live": live}
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "live-smoke.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    (REPORTS / "live-smoke.md").write_text(render(report), encoding="utf-8")
    print(render(report))
    ok = live.get("status_final") == "completed" and all(x["status"] == "succeeded" for x in live["llm_calls"])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(aio.run(main()))
