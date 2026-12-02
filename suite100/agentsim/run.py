#!/usr/bin/env python3
"""Run the 30 simulated agent tasks against an OpenAI-compatible endpoint (stdlib only).

usage: run.py MODEL_ID [--base http://127.0.0.1:1111/v1] [--resume] [--only T01,I,W03]
The model replies with one JSON object per turn; the simulator answers. Nothing real is touched.
Saved to ../results/agentsim/<model>.json after every model reply; --resume skips finished tasks.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import llm  # noqa: E402
import sim  # noqa: E402
import tasks as T  # noqa: E402

# Grammar-constrained output: the model can only produce a tool call or a final answer.
REPLY_SCHEMA = {"type": "json_schema", "json_schema": {"name": "agent_reply", "strict": True, "schema": {
    "type": "object",
    "properties": {"tool": {"type": "string"}, "args": {"type": "object"}, "final": {"type": "string"}},
    "additionalProperties": False}}}

CONTEXT_CHARS = 36000  # keep the conversation inside a 16k-token window


def trimmed(messages):
    """Drop the oldest tool exchanges (never the task itself) when the transcript gets too long."""
    msgs = list(messages)
    while sum(len(m["content"]) for m in msgs) > CONTEXT_CHARS and len(msgs) > 5:
        del msgs[1:3]
    return msgs


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("model")
    ap.add_argument("--base", default=llm.DEFAULT_BASE)
    ap.add_argument("--out")
    ap.add_argument("--only", default="")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--constrain", action="store_true", help="grammar-constrain replies to the JSON protocol")
    a = ap.parse_args()
    out = a.out or os.path.join(ROOT, "results", "agentsim", llm.safe_name(a.model) + ("+constrained" if a.constrain else "") + ".json")
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    todo = [t for t in T.TASKS if not only or any(t["id"].startswith(o) for o in only)]
    state = llm.load_json(out, {}) if (a.resume or only) else {}
    state.update({"model": a.model + (" +constrained" if a.constrain else ""), "base": a.base, "suite": "agentsim"})
    state.setdefault("tasks", {})
    for n, t in enumerate(todo, 1):
        if a.resume and state["tasks"].get(t["id"], {}).get("done"):
            continue
        ep = sim.Episode(t)
        messages = [{"role": "user", "content": ep.first_message()}]
        rec = {"replies": [], "seconds": 0.0, "completion_tokens": 0, "done": False, "error": None}
        state["tasks"][t["id"]] = rec
        while not ep.done:
            r = llm.chat(a.base, a.model, trimmed(messages), max_tokens=400, timeout=a.timeout,
                         response_format=REPLY_SCHEMA if a.constrain else None)
            rec["seconds"] = round(rec["seconds"] + (r["seconds"] or 0), 2)
            rec["completion_tokens"] += r["completion_tokens"] or 0
            if r["error"]:
                rec["error"] = r["error"]
                break
            rec["replies"].append(r["text"])
            obs = ep.step(r["text"])
            llm.save_json(out, state)
            if obs is not None:
                messages += [{"role": "assistant", "content": r["text"]}, {"role": "user", "content": obs}]
        if not rec["error"]:
            rec["done"] = True
            s = ep.score()
            rec.update({"stop": s["stop"], "success_at_run_time": s["success"]})
        llm.save_json(out, state)
        s = ep.score()
        print(f"[{n}/{len(todo)}] {t['id']} {'PASS' if s['success'] else 'FAIL'} steps={s['steps']} {rec['seconds']}s" + (f"  ERROR {rec['error']}" if rec["error"] else f"  {s['detail']}"), flush=True)
    print("saved", out)


if __name__ == "__main__":
    main()
