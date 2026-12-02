#!/usr/bin/env python3
"""Delegation test runner: a manager model plans, a worker model executes, the manager merges.

usage:
  run.py MANAGER_ID WORKER_ID [--phase plan|work|merge|all] [--base URL] [--resume] [--only D01,D02]
  run.py --baseline MODEL_ID [--base URL] [--resume]

Phases are batched across all jobs, so only one model has to be loaded at a time:
  run.py M W --phase plan     (manager loaded)
  run.py M W --phase work     (worker loaded)
  run.py M W --phase merge    (manager loaded)
Everything is saved to ../results/delegate/<manager>__<worker>.json after every call.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import importlib.util  # noqa: E402
import llm  # noqa: E402

_spec = importlib.util.spec_from_file_location("delegate_grade", os.path.join(HERE, "grade.py"))
DG = importlib.util.module_from_spec(_spec)  # delegate/grade.py: plan parsing
sys.modules["delegate_grade"] = DG
_spec.loader.exec_module(DG)

PLAN = """You are the MANAGER of a small team of worker agents. Split the job below into subtasks for them.

How it works:
- Each worker receives ONLY three things: your instruction, your output_format, and the full text of the inputs you list in input_ref. A worker cannot see this message, the job description, the other workers or any other input. Copy every rule, definition or question a worker needs into its instruction.
- Subtasks run in parallel. No subtask may depend on another subtask's output.
- Afterwards you will receive the workers' outputs (not the original inputs) and must write the final answer in the FINAL FORMAT below, so ask the workers for everything the final answer needs.
- Every input must be assigned to at least one subtask. You see only a short description of each input here.

Reply with STRICT JSON only, no commentary: a list of 2 to 6 objects of this shape
[{"id": "t1", "instruction": "...", "input_ref": ["<input id>", "<input id>"], "output_format": "..."}]

JOB
%(brief)s

FINAL FORMAT (for your merge later)
%(final_format)s

AVAILABLE INPUTS (id: description)
%(inputs)s"""

MERGE = """You are the MANAGER. Your workers have finished. Write the final answer for the job using only their outputs below. Keep every item they produced unless it is a duplicate, and do not change their values.

JOB
%(brief)s

FINAL FORMAT
%(final_format)s

WORKER OUTPUTS
%(outputs)s

Reply with the final answer only."""

BASELINE = """%(brief)s

Reply in this format:
%(final_format)s

INPUTS
%(inputs)s"""


def unit_text(job, ids):
    by = {u["id"].upper(): u for u in job["units"]}
    return "\n\n".join(f"[input {by[i.upper()]['id']}]\n{by[i.upper()]['text']}" for i in ids if i.upper() in by)


def done(rec):
    return bool(rec and rec.get("text") and not rec.get("error"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("models", nargs="*", help="MANAGER_ID WORKER_ID")
    ap.add_argument("--baseline", metavar="MODEL_ID")
    ap.add_argument("--phase", choices=["plan", "work", "merge", "all"], default="all")
    ap.add_argument("--base", default=llm.DEFAULT_BASE)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--max-chars", type=int, default=30000, help="baseline only: inputs are cut to this many characters to fit the context")
    a = ap.parse_args()
    jobs = llm.load_json(os.path.join(HERE, "jobs.json"), [])
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    if only:
        jobs = [j for j in jobs if j["id"] in only]
    outdir = os.path.join(ROOT, "results", "delegate")

    if a.baseline:
        out = os.path.join(outdir, "baseline__" + llm.safe_name(a.baseline) + ".json")
        state = llm.load_json(out, {}) if a.resume or only else {}
        state.update({"mode": "baseline", "model": a.baseline})
        state.setdefault("jobs", {})
        for j in jobs:
            if a.resume and done(state["jobs"].get(j["id"])):
                continue
            inputs = unit_text(j, [u["id"] for u in j["units"]])
            cut = len(inputs) > a.max_chars
            r = llm.chat(a.base, a.baseline, [{"role": "user", "content": BASELINE % {"brief": j["brief"], "final_format": j["final_format"], "inputs": inputs[:a.max_chars]}}],
                         max_tokens=1500, timeout=a.timeout)
            r["truncated"] = cut
            state["jobs"][j["id"]] = r
            llm.save_json(out, state)
            print(f"baseline {j['id']} {r['seconds']}s" + (" (inputs truncated)" if cut else "") + (f" ERROR {r['error']}" if r["error"] else ""), flush=True)
        print("saved", out)
        return

    if len(a.models) != 2:
        ap.error("give MANAGER_ID and WORKER_ID, or --baseline MODEL_ID")
    manager, worker = a.models
    out = os.path.join(outdir, f"{llm.safe_name(manager)}__{llm.safe_name(worker)}.json")
    fresh = a.phase in ("plan", "all") and not a.resume and not only
    state = {} if fresh else llm.load_json(out, {})
    state.update({"mode": "delegate", "manager": manager, "worker": worker})
    state.setdefault("jobs", {})

    if a.phase in ("plan", "all"):
        for j in jobs:
            rec = state["jobs"].setdefault(j["id"], {})
            if a.resume and done(rec.get("plan")):
                continue
            inputs = "\n".join(f"{u['id']}: {u['desc']} ({len(u['text'])} characters)" + (" [shared: give it to every worker that needs it]" if u["shared"] else "") for u in j["units"])
            rec["plan"] = llm.chat(a.base, manager, [{"role": "user", "content": PLAN % {"brief": j["brief"], "final_format": j["final_format"], "inputs": inputs}}], max_tokens=2000, timeout=a.timeout)
            rec.pop("work", None)
            rec.pop("merge", None)
            llm.save_json(out, state)
            print(f"plan  {j['id']} {rec['plan']['seconds']}s" + (f" ERROR {rec['plan']['error']}" if rec["plan"]["error"] else ""), flush=True)

    if a.phase in ("work", "all"):
        for j in jobs:
            rec = state["jobs"].setdefault(j["id"], {})
            subs, err = DG.parse_plan((rec.get("plan") or {}).get("text", ""))
            if subs is None:
                print(f"work  {j['id']} skipped: {err}", flush=True)
                continue
            work = rec.setdefault("work", {})
            for s in subs[:6]:
                if a.resume and done(work.get(s["id"])):
                    continue
                prompt = f"{s['instruction']}\n\nOUTPUT FORMAT\n{s['output_format']}\n\nINPUT\n{unit_text(j, s['input_ref']) or '(no input was attached)'}"
                work[s["id"]] = llm.chat(a.base, worker, [{"role": "user", "content": prompt}], max_tokens=1200, timeout=a.timeout)
                work[s["id"]]["input_ref"] = s["input_ref"]
                llm.save_json(out, state)
                print(f"work  {j['id']}/{s['id']} {work[s['id']]['seconds']}s" + (f" ERROR {work[s['id']]['error']}" if work[s["id"]]["error"] else ""), flush=True)

    if a.phase in ("merge", "all"):
        for j in jobs:
            rec = state["jobs"].setdefault(j["id"], {})
            if not rec.get("work"):
                print(f"merge {j['id']} skipped: no worker outputs", flush=True)
                continue
            if a.resume and done(rec.get("merge")):
                continue
            outputs = "\n\n".join(f"### {sid} (inputs: {', '.join(w.get('input_ref', []))})\n{w.get('text') or '(no output)'}" for sid, w in rec["work"].items())
            rec["merge"] = llm.chat(a.base, manager, [{"role": "user", "content": MERGE % {"brief": j["brief"], "final_format": j["final_format"], "outputs": outputs}}], max_tokens=1500, timeout=a.timeout)
            llm.save_json(out, state)
            print(f"merge {j['id']} {rec['merge']['seconds']}s" + (f" ERROR {rec['merge']['error']}" if rec["merge"]["error"] else ""), flush=True)
    print("saved", out)


if __name__ == "__main__":
    main()
