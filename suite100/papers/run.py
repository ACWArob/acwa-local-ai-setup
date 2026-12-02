#!/usr/bin/env python3
"""Write the six long-form papers with one model (stdlib only).

usage: run.py MODEL_ID [--base http://127.0.0.1:1111/v1] [--resume] [--only P1,P4]
Saves ../results/papers/<model>.json after every paper, plus the raw papers as ../results/papers/<model>/<id>.md.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import llm  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("model")
    ap.add_argument("--base", default=llm.DEFAULT_BASE)
    ap.add_argument("--only", default="")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--timeout", type=int, default=900)
    a = ap.parse_args()
    name = llm.safe_name(a.model)
    out = os.path.join(ROOT, "results", "papers", name + ".json")
    prompts = llm.load_json(os.path.join(HERE, "prompts.json"), [])
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    if only:
        prompts = [p for p in prompts if p["id"] in only]
    state = llm.load_json(out, {}) if (a.resume or only) else {}
    state.update({"model": a.model, "base": a.base, "suite": "papers"})
    state.setdefault("papers", {})
    for p in prompts:
        prev = state["papers"].get(p["id"])
        if a.resume and prev and prev.get("text") and not prev.get("error"):
            continue
        r = llm.chat(a.base, a.model, [{"role": "user", "content": p["prompt"]}], max_tokens=p["max_tokens"], timeout=a.timeout)
        state["papers"][p["id"]] = r
        llm.save_json(out, state)
        os.makedirs(os.path.join(ROOT, "results", "papers", name), exist_ok=True)
        with open(os.path.join(ROOT, "results", "papers", name, p["id"] + ".md"), "w", encoding="utf-8") as f:
            f.write(r["text"] or "")
        print(f"{p['id']} {p['topic']}: {r['seconds']}s, {len((r['text'] or '').split())} words" + (f"  ERROR {r['error']}" if r["error"] else ""), flush=True)
    print("saved", out)


if __name__ == "__main__":
    main()
