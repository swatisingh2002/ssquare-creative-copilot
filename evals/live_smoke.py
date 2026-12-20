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

Free real models need no spending flags, because they cannot cost anything: LLM_PROVIDER=ollama (a model on this
machine) or LLM_PROVIDER=groq with GROQ_API_KEY (Groq's free plan). Those runs write evals/reports/free-smoke.md
and .json instead:

    LLM_PROVIDER=ollama OLLAMA_MODEL=qwen3:8b uv run python -m evals.live_smoke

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
    # A local model on a CPU can take minutes per step, so wait as long as the workflow itself may run.
    wait_s = max(60.0, settings.workflow_timeout_s + 30)
    async with app_client(settings) as c:
        await login(c)
        _, run, ms = await start(c, REQUEST, timeout=wait_s)
        out: dict[str, Any] = {"status_after_request": run["status"], "request_ms": round(ms)}
        approvals = await pending(c)
        if run["status"] == "awaiting_approval" and approvals:
            r = await decide(c, approvals[0], "approve")
            out["approve_http"] = r.status_code
            deadline = time.monotonic() + wait_s
            while c.deps.runner.tasks and time.monotonic() < deadline:  # type: ignore[attr-defined]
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
    free = report.get("free_provider")
    lines = [
        "# Live-model smoke test", "",
        f"Generated {report['generated_at']} · model `{report['model']}` · "
        + (f"free provider `{free}`, $0" if free else f"cap ${report['max_usd']:.2f}"), "",
        "* Free provider: no money can be spent." if free else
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
    env = {**os.environ, "DATABASE_URL": EVAL_DB}
    if live_settings.llm_provider in ("ollama", "groq"):
        prov = live_settings.llm_provider
        model = live_settings.ollama_model if prov == "ollama" else live_settings.groq_model
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=API_DIR, env=env, check=True,
                       capture_output=True)
        live = await journey(live_settings)
        report = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "model": model,
                  "free_provider": prov, "max_usd": 0.0, "projected_usd": 0.0, "live": live}
        return write_report(report, "free-smoke")
    if live_settings.llm_provider != "openai":
        print("Set LLM_PROVIDER=ollama, groq or openai to run the live smoke test.", file=sys.stderr)
        return 2
    if not args.allow_spend or args.max_usd is None or args.max_usd <= 0:
        print("This run calls a paid API. Pass --allow-spend and --max-usd <dollars> to confirm the budget.",
              file=sys.stderr)
        return 2
    model = live_settings.openai_model
    pin, pout = PRICES_PER_M[model]  # Settings already refuses a model without a price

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
    return write_report(report, "live-smoke")


def write_report(report: dict[str, Any], name: str) -> int:
    live = report["live"]
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / f"{name}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    (REPORTS / f"{name}.md").write_text(render(report), encoding="utf-8")
    print(render(report))
    ok = live.get("status_final") == "completed" and all(x["status"] == "succeeded" for x in live["llm_calls"])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(aio.run(main()))
