#!/usr/bin/env python3
"""Deterministic grader for the delegation test (manager plans, workers execute, manager merges).

usage:
  grade.py --selftest
  grade.py ../results/delegate/<manager>__<worker>.json [../results/delegate/baseline__<model>.json ...]

Per job: (a) plan validity, (b) self-containedness of each instruction, (c) final answer vs the computed key,
(d) loss: items the workers produced that the merge dropped or altered.
"""
import json
import os
import re
import sys

import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, path):
    """Load a module by file path under a unique name (several folders here have a grade.py)."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


G = _load("suite100_grade", os.path.join(os.path.dirname(HERE), "grade.py"))  # the main suite's primitives

DEPENDENT = (r"\bsee (above|below|earlier)\b|\bas above\b|\bsame as (before|above|t\d|sub-?task|the (first|previous))|"
             r"(output|results?|answers?|findings|list) (of|from) (t\d|sub-?task|task \d|the (first|previous|other|earlier))|"
             r"\b(previous|preceding|earlier|other) (sub-?tasks?|workers?|steps?)\b|\bafter (t\d|sub-?task|the (first|previous))|"
             r"\bonce (t\d|sub-?task \d|the (first|previous))|\b(wait for|depends on|building on|continue from)\b|\bthe rest of the job\b")
UNSEEN = (r"\bthe (playbook|job description|job brief|brief above|rules above|above rules|list above|claims above|questions above|"
          r"original (text|document|job|list)|full (document|digest|guide|list)|manager)\b|\bas (described|stated|mentioned|discussed|given) (above|earlier|before|previously)\b|"
          r"\b(mentioned|given|listed|described) (above|earlier|previously)\b")


def load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


def parse_plan(text):
    ok, obj = G.extract_json(G.strip_think(text or ""))
    if not ok:
        return None, "plan is not valid JSON"
    if isinstance(obj, dict):
        for k in ("subtasks", "tasks", "plan"):
            if isinstance(obj.get(k), list):
                obj = obj[k]
                break
    if not isinstance(obj, list) or not all(isinstance(x, dict) for x in obj):
        return None, "plan JSON is not a list of subtask objects"
    subs = []
    for n, x in enumerate(obj, 1):
        ref = x.get("input_ref", [])
        if isinstance(ref, str):
            ref = [r.strip() for r in re.split(r"[,\s]+", ref) if r.strip()]
        subs.append({"id": str(x.get("id", f"t{n}")), "instruction": str(x.get("instruction", "") or ""),
                     "input_ref": [str(r) for r in ref] if isinstance(ref, list) else [], "output_format": str(x.get("output_format", "") or ""),
                     "_has": [k for k in ("id", "instruction", "input_ref", "output_format") if k in x]})
    return subs, None


def grade_plan(job, text):
    subs, err = parse_plan(text)
    if subs is None:
        return {"valid": False, "problems": [err], "n_subtasks": 0, "coverage": 0.0, "duplicated_units": 0}, None
    probs = []
    units = {u["id"].upper(): u for u in job["units"]}
    if not 2 <= len(subs) <= 6:
        probs.append(f"{len(subs)} subtasks (need 2-6)")
    if len({s["id"] for s in subs}) != len(subs):
        probs.append("duplicate subtask ids")
    assigned = {}
    for s in subs:
        missing = [k for k in ("id", "instruction", "input_ref", "output_format") if k not in s["_has"]]
        if missing:
            probs.append(f"{s['id']}: missing field(s) {missing}")
        if not s["instruction"].strip():
            probs.append(f"{s['id']}: empty instruction")
        if not s["input_ref"]:
            probs.append(f"{s['id']}: no input_ref")
        for r in s["input_ref"]:
            if r.upper() not in units:
                probs.append(f"{s['id']}: unknown input_ref {r}")
            else:
                assigned.setdefault(r.upper(), []).append(s["id"])
        others = [o["id"] for o in subs if o["id"] != s["id"] and len(o["id"]) >= 2]
        if re.search(DEPENDENT, s["instruction"], re.I):
            probs.append(f"{s['id']}: depends on another subtask or says 'see above'")
        elif any(re.search(rf"(?<![\w-]){re.escape(o)}(?![\w-])", s["instruction"]) for o in others if not re.fullmatch(r"\d+", o)):
            probs.append(f"{s['id']}: refers to another subtask by id")
    plain = [u for u in units if not units[u]["shared"]]
    covered = [u for u in plain if u in assigned]
    coverage = len(covered) / len(plain) if plain else 1.0
    if coverage < 1:
        probs.append(f"coverage {len(covered)}/{len(plain)}: unassigned {[u for u in plain if u not in assigned][:6]}")
    dup = [u for u in plain if len(assigned.get(u, [])) > 1]
    if len(dup) > len(plain) / 2:
        probs.append(f"{len(dup)} inputs are assigned to more than one subtask")
    return {"valid": not probs, "problems": probs, "n_subtasks": len(subs), "coverage": round(coverage, 3), "duplicated_units": len(dup)}, subs


def self_contained(job, subs):
    if not subs:
        return 0.0, ["no plan"]
    units = {u["id"].upper(): u for u in job["units"]}
    good, probs = 0, []
    for s in subs:
        p = []
        both = s["instruction"] + "\n" + s["output_format"]
        if len(G.words(s["instruction"])) < 6:
            p.append("instruction under 6 words")
        if len(G.words(s["output_format"])) < 3 or re.search(r"same as|see above", s["output_format"], re.I):
            p.append("no usable output format")
        m = re.search(UNSEEN, s["instruction"], re.I)
        if m:
            p.append(f"refers to material the worker cannot see ('{m.group(0)}')")
        lacking = [rx for rx in job.get("must_carry", []) if not re.search(rx, both, re.I)]
        if lacking:
            p.append(f"does not carry what the worker needs ({len(lacking)} of {len(job['must_carry'])} essentials missing)")
        need = [r for r in job.get("required_refs_each", []) if r.upper() not in [x.upper() for x in s["input_ref"]]]
        if need and not (job.get("carry_instead") and all(re.search(rx, both, re.I) for rx in job["carry_instead"])):
            p.append(f"worker is not given {need}")
        if p:
            probs.append(f"{s['id']}: " + "; ".join(p))
        else:
            good += 1
    return round(good / len(subs), 3), probs


def grade_final(job, text):
    sc = {"prompt": job["brief"] + "\n" + job["final_format"] + "\n" + "\n".join(u["text"] for u in job["units"]), "checks": job["checks"]}
    return G.grade(sc, text or "")


def _keyed(text, key_rx, val_rx):
    out = {}
    for ln in G.nonempty_lines(text):
        ln = G.unmark(ln)
        for m in re.finditer(key_rx, ln, re.I):
            k = m.group(0).upper()
            if k in out:
                continue
            v = ""
            if val_rx:
                mv = re.search(val_rx, ln[m.end():], re.I)
                v = re.sub(r"[\s_]+", "_", mv.group(0).upper()) if mv else ""
                if mv and re.fullmatch(r"[\d.,]+", mv.group(0)):
                    v = G.norm_num(mv.group(0))
                if not mv:
                    continue
            out[k] = v
    return out


def loss(job, work, final):
    """Share of the workers' items that the merge dropped or changed (None when workers produced none)."""
    spec = job["loss"]
    wtext = "\n".join(G.strip_think(t or "") for t in work.values())
    final = G.strip_think(final or "")
    if spec["kind"] == "keyed":
        wi, fi = _keyed(wtext, spec["key"], spec.get("value")), _keyed(final, spec["key"], spec.get("value"))
        if not wi:
            return None, []
        lost = [k for k, v in wi.items() if k not in fi or (spec.get("value") and fi[k] != v)]
    elif spec["kind"] == "set":
        wi = {x.lower().replace("’", "'") for x in re.findall(spec["item"], wtext)}
        fi = {x.lower().replace("’", "'") for x in re.findall(spec["item"], final)}
        if not wi:
            return None, []
        lost = sorted(wi - fi)
    else:
        wi = [rx for rx in spec["facts"] if re.search(rx, wtext, re.I)]
        if not wi:
            return None, []
        lost = [rx for rx in wi if not re.search(rx, final, re.I)]
    return round(len(lost) / len(wi), 3), lost[:8]


def grade_job(job, rec):
    plan_text = (rec.get("plan") or {}).get("text", "") if isinstance(rec.get("plan"), dict) else rec.get("plan", "")
    work = {k: (v.get("text", "") if isinstance(v, dict) else v) for k, v in (rec.get("work") or {}).items()}
    merge = (rec.get("merge") or {}).get("text", "") if isinstance(rec.get("merge"), dict) else rec.get("merge", "")
    plan, subs = grade_plan(job, plan_text)
    sc, sc_probs = self_contained(job, subs)
    fin = grade_final(job, merge)
    ls, lost = loss(job, work, merge)
    return {"plan": plan, "self_contained": sc, "self_contained_problems": sc_probs, "final_pass": fin["pass"], "final_checks": fin["checks"],
            "loss": ls, "lost_items": lost, "full_marks": bool(plan["valid"] and sc == 1.0 and fin["pass"] and ls == 0)}


def score_file(path):
    """Summary dict for one results file (delegated run or single-pass baseline)."""
    with open(path, encoding="utf-8") as f:
        res = json.load(f)
    jobs = load("jobs.json")
    recs = res.get("jobs", {})
    if res.get("mode") == "baseline":
        rows = {j["id"]: grade_final(j, (recs.get(j["id"]) or {}).get("text", "")) for j in jobs if j["id"] in recs}
        return {"mode": "baseline", "model": res.get("model"), "jobs_run": len(rows), "final_pass": sum(r["pass"] for r in rows.values()),
                "per_job": {k: {"final_pass": r["pass"]} for k, r in rows.items()},
                "truncated": sum(1 for r in recs.values() if r.get("truncated"))}
    rows = {j["id"]: grade_job(j, recs[j["id"]]) for j in jobs if j["id"] in recs}
    n = len(rows) or 1
    losses = [r["loss"] for r in rows.values() if r["loss"] is not None]
    return {"mode": "delegate", "manager": res.get("manager"), "worker": res.get("worker"), "jobs_run": len(rows),
            "plan_valid": sum(r["plan"]["valid"] for r in rows.values()), "self_contained_avg": round(sum(r["self_contained"] for r in rows.values()) / n, 3),
            "final_pass": sum(r["final_pass"] for r in rows.values()), "loss_avg": round(sum(losses) / len(losses), 3) if losses else None,
            "full_marks": sum(r["full_marks"] for r in rows.values()), "per_job": rows}


def selftest():
    jobs, refs = load("jobs.json"), load("reference.json")
    full = badplan = badmerge = 0
    bad = False
    for j in jobs:
        r = refs[j["id"]]
        g = grade_job(j, {"plan": r["plan"], "work": r["work"], "merge": r["merge"]})
        full += g["full_marks"]
        if not g["full_marks"]:
            bad = True
            print("REFERENCE NOT FULL MARKS", j["id"], g["plan"]["problems"], g["self_contained_problems"],
                  [(d["type"], d["detail"]) for d in g["final_checks"] if not d["ok"]], "loss", g["loss"], g["lost_items"])
        b = grade_job(j, {"plan": r["bad_plan"], "work": r["work"], "merge": r["merge"]})
        ok = (not b["plan"]["valid"]) and b["self_contained"] < 1
        badplan += ok
        if not ok:
            bad = True
            print("BAD PLAN NOT CAUGHT", j["id"], b["plan"], b["self_contained"])
        m = grade_job(j, {"plan": r["plan"], "work": r["work"], "merge": r["bad_merge"]})
        ok = (not m["final_pass"]) and (m["loss"] or 0) > 0
        badmerge += ok
        if not ok:
            bad = True
            print("BAD MERGE NOT CAUGHT", j["id"], m["final_pass"], m["loss"])
        e = grade_job(j, {"plan": "", "work": {}, "merge": ""})
        if e["plan"]["valid"] or e["final_pass"]:
            bad = True
            print("EMPTY RUN PASSES", j["id"])
    n = len(jobs)
    print(f"delegate: {full}/{n} reference runs score full marks (valid plan, self-contained, correct final, zero loss)")
    print(f"delegate: {badplan}/{n} bad plans fail (missing coverage, dependent subtask, unknown input)")
    print(f"delegate: {badmerge}/{n} bad merges fail the key and show loss > 0")
    return 1 if bad or not n else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    for p in [a for a in argv if not a.startswith("-")]:
        s = score_file(p)
        if s["mode"] == "baseline":
            print(f"single-pass baseline {s['model']}: final answers correct {s['final_pass']}/{s['jobs_run']}" + (f" ({s['truncated']} prompts truncated)" if s["truncated"] else ""))
            continue
        print(f"manager {s['manager']} + worker {s['worker']}: plans valid {s['plan_valid']}/{s['jobs_run']}, self-contained {s['self_contained_avg']:.2f}, "
              f"final correct {s['final_pass']}/{s['jobs_run']}, merge loss {s['loss_avg']}, full marks {s['full_marks']}/{s['jobs_run']}")
        for jid, r in s["per_job"].items():
            print(f"  {jid} plan={'ok ' if r['plan']['valid'] else 'BAD'} subtasks={r['plan']['n_subtasks']} self-contained={r['self_contained']:.2f} final={'PASS' if r['final_pass'] else 'FAIL'} loss={r['loss']}")
            if "-v" in argv:
                for x in r["plan"]["problems"] + r["self_contained_problems"]:
                    print("      plan:", x)
                for d in r["final_checks"]:
                    if not d["ok"]:
                        print("      final:", d["type"], d["detail"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
