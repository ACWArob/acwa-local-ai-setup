#!/usr/bin/env python3
"""Run the 100 scenarios against an OpenAI-compatible endpoint (stdlib only).

usage: run.py MODEL_ID [--base http://127.0.0.1:1111/v1] [--out results/<model>.json] [--only ids] [--resume]
       --only takes ids or id prefixes, comma separated (e.g. W01,E,A1).
Results are written after every scenario; --resume skips ids that already have an answer.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import llm  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("model")
    ap.add_argument("--base", default=llm.DEFAULT_BASE)
    ap.add_argument("--out")
    ap.add_argument("--only", default="")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()
    out = a.out or os.path.join(HERE, "results", llm.safe_name(a.model) + ".json")
    scenarios = llm.load_json(os.path.join(HERE, "scenarios.json"), [])
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    if only:
        scenarios = [s for s in scenarios if any(s["id"].startswith(o) for o in only)]
    state = llm.load_json(out, {}) if (a.resume or only) else {}
    state.setdefault("results", {})
    state.update({"model": a.model, "base": a.base, "suite": "suite100"})
    for n, sc in enumerate(scenarios, 1):
        prev = state["results"].get(sc["id"])
        if a.resume and prev and prev.get("text") and not prev.get("error"):
            continue
        r = llm.chat(a.base, a.model, [{"role": "user", "content": sc["prompt"]}], max_tokens=sc["max_tokens"], timeout=a.timeout)
        state["results"][sc["id"]] = r
        llm.save_json(out, state)
        print(f"[{n}/{len(scenarios)}] {sc['id']} {r['seconds']}s {r['completion_tokens']} tok" + (f"  ERROR {r['error']}" if r["error"] else ""), flush=True)
    print("saved", out)


if __name__ == "__main__":
    main()
