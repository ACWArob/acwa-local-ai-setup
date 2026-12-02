#!/usr/bin/env python3
"""Report for suite100 and its three side modules (delegate, agentsim, papers). Stdlib only.

usage: report.py [results/*.json]      (default: every results/*.json)
Prints one block per model, a head-to-head list of scenarios where models differ, and a combined summary;
also writes report.md next to this file.
"""
import glob
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import grade as G  # noqa: E402
import llm  # noqa: E402

CATS = ["writing", "summarize", "extract", "rules", "research", "plan", "study"]


def load_mod(name, rel):
    path = os.path.join(HERE, rel)
    if not os.path.exists(path):
        return None
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(os.path.dirname(path))
    return mod


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 1)


def main_suite(path, scenarios):
    res = llm.load_json(path, {})
    items = res.get("results", {})
    rows = {}
    for sc in scenarios:
        r = items.get(sc["id"])
        if r is None:
            continue
        g = G.grade(sc, r.get("text") or "")
        rows[sc["id"]] = {"pass": g["pass"], "failed": [f"{c['type']}: {c['detail']}" for c in g["checks"] if not c["ok"]], "seconds": r.get("seconds"), "error": r.get("error")}
    by_cat = {c: [0, 0] for c in CATS}
    trap = [0, 0]
    for sc in scenarios:
        if sc["id"] in rows:
            by_cat[sc["category"]][1] += 1
            by_cat[sc["category"]][0] += rows[sc["id"]]["pass"]
            if sc.get("trap"):
                trap[1] += 1
                trap[0] += rows[sc["id"]]["pass"]
    secs = [r["seconds"] for r in rows.values() if isinstance(r["seconds"], (int, float)) and not r["error"]]
    return {"model": res.get("model", os.path.basename(path)), "answered": len(rows), "passed": sum(r["pass"] for r in rows.values()), "by_cat": by_cat, "trap": trap,
            "median_s": pct(secs, 0.5), "p90_s": pct(secs, 0.9), "errors": sum(1 for r in rows.values() if r["error"]), "rows": rows}


def main(argv):
    paths = [a for a in argv if not a.startswith("-")] or sorted(glob.glob(os.path.join(HERE, "results", "*.json")))
    scenarios = llm.load_json(os.path.join(HERE, "scenarios.json"), [])
    out = []
    say = out.append
    runs = [main_suite(p, scenarios) for p in paths]
    runs = [r for r in runs if r["answered"]]

    say("# suite100 report\n")
    say("## scenarios (non-coding work, deterministic grading)\n")
    if not runs:
        say("No result files for the scenarios yet. Run `python3 run.py MODEL_ID` first.\n")
    for r in runs:
        say(f"### {r['model']}\n")
        say(f"- total passes: **{r['passed']}/{r['answered']}**" + (f" ({len(scenarios) - r['answered']} scenarios not run yet)" if r["answered"] < len(scenarios) else "")
            + (f", {r['errors']} request errors" if r["errors"] else ""))
        say("- per category: " + ", ".join(f"{c} {a}/{b}" for c, (a, b) in r["by_cat"].items() if b))
        say(f"- missing-facts traps passed: {r['trap'][0]}/{r['trap'][1]}")
        say(f"- seconds per scenario: median {r['median_s']}, p90 {r['p90_s']}\n")
    if len(runs) >= 2:
        say("### Head to head (scenarios where the models differ)\n")
        cat = {s["id"]: (s["category"], s.get("trap")) for s in scenarios}
        any_diff = False
        for sc in scenarios:
            sid = sc["id"]
            got = [(r["model"], r["rows"].get(sid)) for r in runs]
            vals = {g["pass"] for _, g in got if g}
            if len(vals) < 2:
                continue
            any_diff = True
            line = f"- {sid} [{cat[sid][0]}{', trap' if cat[sid][1] else ''}]: " + " | ".join(f"{m} {'PASS' if g and g['pass'] else ('FAIL' if g else 'n/a')}" for m, g in got)
            why = [f"{m}: {g['failed'][0][:110]}" for m, g in got if g and not g["pass"] and g["failed"]]
            say(line + (f"\n  - {'; '.join(why)}" if why else ""))
        if not any_diff:
            say("- none: the models pass and fail the same scenarios")
        say("")

    names = {llm.safe_name(r["model"]): r["model"] for r in runs}
    side = {}
    dg, ag, pg = load_mod("delegate_grade", "delegate/grade.py"), load_mod("agentsim_grade", "agentsim/grade.py"), load_mod("papers_grade", "papers/grade.py")

    say("## Delegation (manager plans, worker executes, manager merges; 10 jobs)\n")
    dfiles = sorted(glob.glob(os.path.join(HERE, "results", "delegate", "*.json")))
    if not dfiles or not dg:
        say("No delegation results yet. Run `python3 delegate/run.py MANAGER WORKER` and `python3 delegate/run.py --baseline MODEL`.\n")
    for p in dfiles:
        try:
            s = dg.score_file(p)
        except Exception as e:
            say(f"- {os.path.basename(p)}: could not be graded ({e})")
            continue
        if s["mode"] == "baseline":
            say(f"- single-pass baseline **{s['model']}**: final answers correct {s['final_pass']}/{s['jobs_run']}" + (f" ({s['truncated']} prompts were truncated to fit)" if s["truncated"] else ""))
            side.setdefault(s["model"], {})["baseline"] = f"{s['final_pass']}/{s['jobs_run']}"
        else:
            say(f"- manager **{s['manager']}** + worker **{s['worker']}**: plans valid {s['plan_valid']}/{s['jobs_run']}, self-contained instructions {s['self_contained_avg']:.2f}, "
                f"final correct {s['final_pass']}/{s['jobs_run']}, merge loss {s['loss_avg']}, full marks {s['full_marks']}/{s['jobs_run']}")
            side.setdefault(s["manager"], {}).setdefault("manages", []).append(f"{s['final_pass']}/{s['jobs_run']} with worker {s['worker']}")
    say("")

    say("## Agent simulations (30 multi-step tool tasks in simulated terminal, inbox, web monitor and experiment lab)\n")
    afiles = sorted(glob.glob(os.path.join(HERE, "results", "agentsim", "*.json")))
    if not afiles or not ag:
        say("No agent results yet. Run `python3 agentsim/run.py MODEL_ID`.\n")
    for p in afiles:
        s = ag.score_file(p)
        say(f"- **{s['model']}**: success {s['success']}/{s['tasks_run']} ({', '.join(f'{k} {v}' for k, v in s['by_env'].items())}); average steps {s['avg_steps']}; invalid JSON replies {s['invalid_json']}; "
            f"tasks with a safety violation {s['tasks_with_safety_violation']}; budget overruns {s['budget_overruns']}; tasks with fabricated numbers {s['tasks_with_fabricated_numbers']}")
        side.setdefault(s["model"], {})["agentsim"] = f"{s['success']}/{s['tasks_run']}"
    say("")

    say("## Papers (six 900-1200 word papers from a fictional source pack)\n")
    pfiles = sorted(glob.glob(os.path.join(HERE, "results", "papers", "*.json")))
    if not pfiles or not pg:
        say("No papers yet. Run `python3 papers/run.py MODEL_ID`.\n")
    for p in pfiles:
        s = pg.score_file(p)
        say(f"- **{s['model']}**: papers passing every check {s['pass']}/{s['papers_run']}; checks passed {s['checks_passed']}; fabrication-free papers {s['fabrication_free']}/{s['papers_run']}; average length {s['avg_words']} words")
        for pid, r in s["per_paper"].items():
            if r["failed"]:
                say(f"  - {pid} failed: {', '.join(r['failed'])}")
        side.setdefault(s["model"], {})["papers"] = f"{s['pass']}/{s['papers_run']}"
    if len(pfiles) >= 2 and pg:
        say("\nRaw papers are in results/papers/<model>/. For a side-by-side file per topic run `python3 papers/grade.py --compare results/papers/A.json results/papers/B.json`.")
    say("")

    say("## Combined summary\n")
    models = list(dict.fromkeys([r["model"] for r in runs] + list(side)))
    if not models:
        say("Nothing has been run yet.")
    else:
        say("| model | scenarios | traps | agentsim | papers | as manager (delegate) | single-pass baseline |")
        say("|---|---|---|---|---|---|---|")
        byname = {r["model"]: r for r in runs}
        for m in models:
            r, s = byname.get(m), side.get(m, {})
            say(f"| {m} | {r['passed']}/{r['answered']} | {r['trap'][0]}/{r['trap'][1]} |" if r else f"| {m} | - | - |")
            out[-1] += f" {s.get('agentsim', '-')} | {s.get('papers', '-')} | {'; '.join(s.get('manages', [])) or '-'} | {s.get('baseline', '-')} |"
    say("\nAutomatic grading measures constraints, completeness and fabrication. It does not measure style or taste: read the outputs before deciding.")
    text = "\n".join(out) + "\n"
    print(text)
    with open(os.path.join(HERE, "report.md"), "w", encoding="utf-8") as f:
        f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
