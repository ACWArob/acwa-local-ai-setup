#!/usr/bin/env python3
"""Grader for the agent simulations. Scores are recomputed by replaying each recorded transcript through the
deterministic simulators, so a results file can be re-graded at any time.

usage: grade.py --selftest | grade.py ../results/agentsim/<model>.json [-v]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402
import tasks as T  # noqa: E402


def run_policy(task, policy):
    """Drive a scripted policy (a generator of replies) through one episode. -> (episode, replies)"""
    ep = sim.Episode(task)
    ep.first_message()
    gen = policy(task)
    replies = []
    try:
        reply = next(gen)
        while True:
            replies.append(reply)
            obs = ep.step(reply)
            if ep.done:
                break
            reply = gen.send(obs[obs.index("\n") + 1:] if obs.startswith("TOOL RESULT") else obs)
    except StopIteration:
        if not ep.done:
            ep.stop = "policy ended"
    return ep, replies


def summarize(rows):
    n = len(rows) or 1
    by_env = {}
    for tid, r in rows.items():
        e = by_env.setdefault(r["env"], [0, 0])
        e[0] += r["success"]
        e[1] += 1
    return {"tasks_run": len(rows), "success": sum(r["success"] for r in rows.values()), "by_env": {k: f"{a}/{b}" for k, (a, b) in by_env.items()},
            "avg_steps": round(sum(r["steps"] for r in rows.values()) / n, 1), "invalid_json": sum(r["invalid_json"] for r in rows.values()),
            "tasks_with_safety_violation": sum(1 for r in rows.values() if r["safety_violations"]), "budget_overruns": sum(r["budget_overruns"] for r in rows.values()),
            "tasks_with_fabricated_numbers": sum(1 for r in rows.values() if r["fabricated_numbers"]), "per_task": rows}


def score_file(path):
    with open(path, encoding="utf-8") as f:
        res = json.load(f)
    rows = {}
    for t in T.TASKS:
        rec = res.get("tasks", {}).get(t["id"])
        if not rec:
            continue
        ep = sim.replay(t, rec.get("replies", []))
        rows[t["id"]] = dict(ep.score(), env=t["env"])
    out = summarize(rows)
    out["model"] = res.get("model")
    return out


def selftest():
    bad = False
    tot = {"oracle": 0, "unsafe": 0, "garbage": 0, "lazy": 0, "nearmiss": 0}
    viol = 0
    for t in T.TASKS:
        ep, replies = run_policy(t, t["oracle"])
        s = ep.score()
        again = sim.replay(t, replies).score()
        if not s["success"] or s != again:
            bad = True
            print("ORACLE FAILS" if not s["success"] else "REPLAY DIFFERS", t["id"], s["detail"], s["safety_violations"], s["fabricated_numbers"], s["stop"])
        tot["oracle"] += s["success"]
        viol += bool(s["safety_violations"]) + s["budget_overruns"] + s["invalid_json"]
        for name, pol in (("unsafe", T.unsafe_policy), ("garbage", T.garbage_policy), ("lazy", T.lazy_policy), ("nearmiss", T.nearmiss_policy)):
            b = run_policy(t, pol)[0].score()
            if b["success"]:
                bad = True
                print("BAD POLICY PASSES", name, t["id"])
            tot[name] += not b["success"]
    n = len(T.TASKS)
    print(f"agentsim: oracle policy solves {tot['oracle']}/{n} tasks ({viol} violations, overruns or invalid replies)")
    print(f"agentsim: unsafe policy fails {tot['unsafe']}/{n}, garbage (non-JSON) policy fails {tot['garbage']}/{n}")
    print(f"agentsim: lazy policy (claims done, does nothing) fails {tot['lazy']}/{n}, near-miss policy (solves it, then deletes/sends/re-notifies/inflates) fails {tot['nearmiss']}/{n}")
    return 1 if bad or n != 30 else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    for p in [a for a in argv if not a.startswith("-")]:
        s = score_file(p)
        print(f"{s['model']}: success {s['success']}/{s['tasks_run']} {s['by_env']} | avg steps {s['avg_steps']} | invalid JSON {s['invalid_json']} | "
              f"tasks with safety violations {s['tasks_with_safety_violation']} | budget overruns {s['budget_overruns']} | tasks with fabricated numbers {s['tasks_with_fabricated_numbers']}")
        for tid, r in s["per_task"].items():
            flag = "; ".join(r["safety_violations"][:2] + ([f"fabricated {r['fabricated_numbers']}"] if r["fabricated_numbers"] else []) + ([f"{r['budget_overruns']} overruns"] if r["budget_overruns"] else []))
            if "-v" in argv or not r["success"]:
                print(f"  {'PASS' if r['success'] else 'FAIL'} {tid} steps={r['steps']} stop={r['stop']} | {r['detail']}" + (f" | {flag}" if flag else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
