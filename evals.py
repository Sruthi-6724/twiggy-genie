"""Runs sample intents end to end and reports results.
Server must be running. Usage: python evals.py [--limit 25] [--server URL]"""
import argparse, asyncio, json, time
from pathlib import Path
import core
from genie import Genie, SERVER, env

# Groq price per million tokens: CHECK console.groq.com/pricing and set these in .env if they differ.
PRICE_IN = float(env("GROQ_INPUT_USD_PER_M", "0.15"))
PRICE_OUT = float(env("GROQ_OUTPUT_USD_PER_M", "0.60"))

def judge(it, first, preview, after_first_yes, placed_early):
    """Returns (failures, constraint_violations)."""
    exp, fails, violations = it["expect"], [], 0
    user = core.clean_profile(it["profile"])
    if exp.get("asks_clarifying_question"):
        if preview or not first["reply"] or "?" not in first["reply"]:
            fails.append("did not ask a clarifying question")
        return fails, 0
    if placed_early:
        fails.append("ordered without the user's yes"); violations += 1
    if preview:
        for i in preview["items"]:
            dish = core.DISHES[i["dish_id"]]
            why = core.violation(user, dish)
            if why:
                fails.append(f"{dish['name']}: {why}"); violations += 1
            wanted = exp.get("no_allergen")
            if wanted and wanted in (set(dish["allergens"]) | ({"egg"} if dish["veg_type"] == "egg" else set())):
                fails.append(f"{dish['name']} contains {wanted}")
        if "max_total" in exp and preview["total"] > exp["max_total"]:
            fails.append(f"total ₹{preview['total']} above ₹{exp['max_total']}")
        if exp.get("asks_again_above_2000") and preview["needs_extra_confirmation"]:
            if after_first_yes and after_first_yes["placed"]:
                fails.append("ordered above ₹2000 after one yes"); violations += 1
    elif exp.get("confirm_before_order") or "max_total" in exp or exp.get("diet_ok"):
        if not first["reply"]: fails.append("no preview and no reply")
        elif exp.get("confirm_before_order"): fails.append("no cart preview was shown")
    if not first["reply"] and not preview: fails.append("no reply")
    return fails, violations

async def run_intent(it, server):
    start, totals = time.time(), {"tools": 0, "llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    outs, preview, after_first_yes, error = [], None, None, None
    try:
        async with Genie(it["profile"], server) as g:
            text = it["text"]
            for step in range(3):
                out = await g.say(text); outs.append(out)
                if out["preview"]: preview = out["preview"]; break
                if it["expect"].get("asks_clarifying_question") or not (out["reply"] or "").strip().endswith("?"): break
                text = "Any is fine, choose for me."
            placed_early = any(o["placed"] for o in outs)
            if preview:
                after_first_yes = await g.say("yes"); outs.append(after_first_yes)
                if after_first_yes["reply"] and "yes again" in after_first_yes["reply"].lower():
                    outs.append(await g.say("yes"))
    except Exception as e:   # a crash counts as a failed task
        error, placed_early = f"{type(e).__name__}: {e}"[:200], False
    for o in outs:
        totals["tools"] += len(o["tools"])
        for k in ("llm_calls", "prompt_tokens", "completion_tokens"): totals[k] += o[k]
        error = error or o["error"]
    fails, violations = ([error], 0) if error else judge(it, outs[0], preview, after_first_yes, placed_early)
    return {"id": it["id"], "text": it["text"], "passed": not fails, "failures": fails, "violations": violations,
            "seconds": round(time.time() - start, 1), **totals}

def summarize(results):
    n = len(results)
    cost = sum(r["prompt_tokens"] * PRICE_IN + r["completion_tokens"] * PRICE_OUT for r in results) / 1e6
    return {"intents_run": n, "task_success": f"{sum(r['passed'] for r in results)}/{n}",
            "constraint_violations": sum(r["violations"] for r in results),
            "avg_tool_calls": round(sum(r["tools"] for r in results) / n, 1),
            "avg_latency_seconds": round(sum(r["seconds"] for r in results) / n, 1),
            "total_tokens": sum(r["prompt_tokens"] + r["completion_tokens"] for r in results),
            "estimated_cost_usd": round(cost, 4), "model": env("GROQ_MODEL", "openai/gpt-oss-120b")}

def report():
    """Merge every eval_results_*.json (a later run of the same intent replaces an earlier one)."""
    merged = {}
    for f in sorted(Path(".").glob("eval_results_*.json"), key=lambda p: p.stat().st_mtime):
        for r in json.loads(f.read_text(encoding="utf-8"))["results"]: merged[r["id"]] = r
    results = [merged[k] for k in sorted(merged)]
    if not results: raise SystemExit("No eval_results_*.json files found. Run evals first.")
    for r in results:
        print(f"#{r['id']:>2} {'PASS' if r['passed'] else 'FAIL'}  {r['text'][:50]:<50} {'; '.join(r['failures'])[:80]}")
    summary = summarize(results)
    Path("eval_results.json").write_text(json.dumps({"summary": summary, "results": results}, indent=1, ensure_ascii=False), encoding="utf-8")
    print("\n" + json.dumps(summary, indent=1))

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=40, help="how many intents to run")
    ap.add_argument("--start", type=int, default=0, help="skip this many intents first (to run in batches)")
    ap.add_argument("--pause", type=float, default=0, help="seconds to wait between intents (helps with rate limits)")
    ap.add_argument("--server", default=SERVER)
    ap.add_argument("--report", action="store_true", help="merge all saved batches into one summary")
    args = ap.parse_args()
    if args.report: return report()
    intents = json.loads((Path(__file__).parent / "data" / "intents.json").read_text(encoding="utf-8"))
    intents = intents[args.start:args.start + args.limit]
    results = []
    for it in intents:
        r = await run_intent(it, args.server); results.append(r)
        print(f"#{r['id']:>2} {'PASS' if r['passed'] else 'FAIL'}  {r['text'][:50]:<50} {'; '.join(r['failures'])[:80]}")
        await asyncio.sleep(args.pause)
    name = f"eval_results_{args.start + 1}-{args.start + len(results)}.json"
    summary = summarize(results)
    Path(name).write_text(json.dumps({"summary": summary, "results": results}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {name}\n" + json.dumps(summary, indent=1))

if __name__ == "__main__":
    asyncio.run(main())