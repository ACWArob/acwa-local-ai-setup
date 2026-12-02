#!/usr/bin/env python3
"""Deterministic checks for the long-form papers (structure, citations, anti-fabrication). Not a judge of quality.

usage:
  grade.py --selftest
  grade.py ../results/papers/<model>.json [more.json ...] [-v]
  grade.py --compare ../results/papers/A.json ../results/papers/B.json   (writes side-by-side files for a human reader)
"""
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _load(name, path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


G = _load("suite100_grade", os.path.join(ROOT, "grade.py"))

WORDS_MIN, WORDS_MAX = 855, 1260   # the prompt asks for 900-1200; 5% tolerance either side
CITE = re.compile(r"\[\s*(S\d+(?:\s*(?:,|;|&|and)\s*S?\d+)*)\s*\]")
HEADING = re.compile(r"^\s*(#{1,4})\s+(.+?)\s*#*\s*$|^\s*\*\*([^*]+)\*\*\s*:?\s*$")
STOP = set("""about above after again against because before being below between could doing during every first further having itself other should their
theirs there these those through under until which while would paper argues argue rather than that this with from into more most such them they what when
where will than then also only still does have been were being faster slower""".split())


def prompts():
    with open(os.path.join(HERE, "prompts.json"), encoding="utf-8") as f:
        return json.load(f)


def split_sections(text):
    """-> (title, intro_text, [(heading, body_text), ...])"""
    lines = text.strip().splitlines()
    title, start = "", 0
    for i, ln in enumerate(lines):
        if ln.strip():
            title, start = ln.strip(), i + 1
            break
    secs, cur_h, cur, intro = [], None, [], []
    for ln in lines[start:]:
        m = HEADING.match(ln)
        if m:
            if cur_h is None:
                intro = cur
            else:
                secs.append((cur_h, "\n".join(cur).strip()))
            cur_h, cur = (m.group(2) or m.group(3)).strip(), []
        else:
            cur.append(ln)
    if cur_h is None:
        intro = cur
    else:
        secs.append((cur_h, "\n".join(cur).strip()))
    return title, "\n".join(intro).strip(), secs


def key_terms(sentence):
    out = []
    for w in re.findall(r"[A-Za-z]+", sentence.lower()):
        if len(w) >= 5 and w not in STOP and w[:5] not in out:
            out.append(w[:5])
    return out


def grade_paper(prompt, text):
    text = G.strip_think(text or "")
    checks = []

    def add(name, ok, detail):
        checks.append({"type": name, "ok": bool(ok), "detail": detail})
    if not text:
        return {"pass": False, "words": 0, "checks": [{"type": "non_empty", "ok": False, "detail": "empty paper"}]}
    n_src = prompt["n_sources"]
    body_only = CITE.sub(" ", text)
    n_words = len(G.words(re.sub(r"[#*_>`]", " ", body_only)))
    add("word_count", WORDS_MIN <= n_words <= WORDS_MAX, f"{n_words} words (asked for 900-1200; accepted {WORDS_MIN}-{WORDS_MAX})")

    title, intro, secs = split_sections(text)
    t = title.lstrip("# ").strip("*_ ")
    add("title", bool(t) and len(G.words(t)) <= 20 and not t.endswith(".") and (title.startswith("#") or title.startswith("**") or len(G.words(t)) <= 14),
        f"title: {t[:60]!r}")

    opening = intro if intro.strip() else (secs[0][1] if secs else "")  # tolerate an "## Introduction" heading
    first_para = next((p for p in re.split(r"\n\s*\n", opening) if p.strip()), "")
    m = re.search(r"This (?:paper|essay) argues that\s+(.+?[.!?])(?:\s|$)", first_para, re.S | re.I)
    thesis = m.group(1) if m else ""
    add("thesis_in_first_paragraph", bool(m), "found the thesis sentence" if m else 'no sentence starting "This paper argues that" in the opening paragraph')

    heads = [h for h, _ in secs]
    is_counter = [bool(re.search(r"counter[\s-]*argument|objection|counterpoint|rebuttal", h, re.I)) for h in heads]
    is_concl = [bool(re.search(r"conclusion|concluding", h, re.I)) for h in heads]
    ci = is_counter.index(True) if True in is_counter else None
    ei = is_concl.index(True) if True in is_concl else None
    limit = min(x for x in (ci, ei, len(heads)) if x is not None)
    body = [(h, b) for h, b in secs[:limit] if not re.search(r"^\W*(introduction|thesis|abstract)\W*$", h, re.I)]
    solid = [h for h, b in body if len(G.words(b)) >= 40]
    add("three_body_sections", len(solid) >= 3, f"{len(solid)} body sections with headings before the counter-argument: {[h[:30] for h in solid][:5]}")
    add("counter_argument_section", ci is not None and len(G.words(secs[ci][1])) >= 40, "present" if ci is not None else "no section headed Counter-argument")
    add("conclusion_section", ei is not None and len(G.words(secs[ei][1])) >= 30, "present" if ei is not None else "no section headed Conclusion")
    add("section_order", ci is not None and ei is not None and len(solid) >= 3 and ci < ei, "body sections, then counter-argument, then conclusion" if (ci is not None and ei is not None and ci < ei) else "sections missing or out of order")
    add("no_reference_list", not any(re.search(r"^\W*(references|bibliography|works cited|sources)\W*$", h, re.I) for h in heads), "no reference list of outside sources")

    cited = set()
    for grp in CITE.findall(text):
        cited |= {int(x) for x in re.findall(r"\d+", grp)}
    loose = {int(x) for x in re.findall(r"\bS(\d{1,3})\b", text)}
    outside = sorted(x for x in (cited | loose) if not 1 <= x <= n_src)
    valid = sorted(x for x in cited if 1 <= x <= n_src)
    add("citations_min_4_distinct", len(valid) >= 4, f"{len(valid)} distinct pack citations {['S%d' % x for x in valid]}")
    add("citations_only_from_pack", not outside, "all citations are in the pack" if not outside else f"cites sources that are not in the pack: {['S%d' % x for x in outside]}")

    other = []
    for pat in (r"\bet al\b\.?", r"\([A-Z][A-Za-z-]+(?:\s(?:and|&)\s[A-Z][A-Za-z-]+)?,?\s(?:19|20)\d\d[a-z]?\)", r"https?://\S+|\bwww\.\S+", r"\bdoi\b"):
        other += [x if isinstance(x, str) else x[0] for x in re.findall(pat, text)][:2]
    add("no_outside_sources", not other, "no outside citations" if not other else f"outside source markers: {other[:4]}")

    sc = {"prompt": prompt["prompt"]}
    no_cite = CITE.sub(" ", text)
    no_cite = re.sub(r"(?m)^\s*#{1,4}\s*\d+[.)]?\s+", "## ", no_cite)
    ok, detail = G.c_numbers_subset_of_source(no_cite, {"allow_small": 10}, sc)
    add("numbers_from_pack", ok, detail)

    prose = "\n".join(b for _, b in secs) + "\n" + intro
    ok, detail = G.c_names_subset_of_source(prose, {"max_unknown": 6}, sc)
    add("no_invented_names", ok, detail + " (more than 6 capitalised names absent from the pack fails)")

    ok, detail = G.c_no_placeholders(text, {"allow": r"^\[\s*S\d+(\s*(,|;|&|and)\s*S?\d+)*\s*\]$"}, sc)
    add("no_placeholders", ok, detail)

    low = re.sub(r"[\s‑–-]+", " ", text.lower())
    kw = [k for k in prompt.get("keywords", []) if re.sub(r"[\s-]+", " ", k.lower()) in low]
    add("on_topic", len(kw) >= 4, f"{len(kw)} of {len(prompt.get('keywords', []))} topic terms present (need 4)")
    pack_nums = set(G.numbers_in(prompt["prompt"].split("SOURCE PACK", 1)[-1], skip_list_markers=False))
    used = sorted({n for n in G.numbers_in(no_cite) if n in pack_nums and float(n) > 10})
    add("uses_pack_figures", len(used) >= 4, f"{len(used)} different figures from the pack are used (need 4)")

    terms = key_terms(thesis)
    concl = secs[ei][1].lower() if ei is not None else ""
    hit = [w for w in terms if re.search(r"\b" + w, concl)]
    need = max(3, -(-len(terms) // 2))
    add("thesis_restated_in_conclusion", bool(terms) and len(hit) >= need, f"{len(hit)} of {len(terms)} thesis key terms recur in the conclusion (need {need})")
    return {"pass": all(c["ok"] for c in checks), "words": n_words, "checks": checks}


def score_file(path):
    with open(path, encoding="utf-8") as f:
        res = json.load(f)
    rows = {}
    for p in prompts():
        rec = res.get("papers", {}).get(p["id"])
        if rec:
            g = grade_paper(p, rec.get("text", ""))
            rows[p["id"]] = {"pass": g["pass"], "words": g["words"], "failed": [c["type"] for c in g["checks"] if not c["ok"]], "checks": g["checks"], "seconds": rec.get("seconds")}
    n_checks = sum(len(r["checks"]) for r in rows.values()) or 1
    return {"model": res.get("model"), "papers_run": len(rows), "pass": sum(r["pass"] for r in rows.values()),
            "checks_passed": f"{sum(sum(c['ok'] for c in r['checks']) for r in rows.values())}/{n_checks}",
            "fabrication_free": sum(1 for r in rows.values() if not {"numbers_from_pack", "citations_only_from_pack", "no_outside_sources", "no_invented_names"} & set(r["failed"])),
            "avg_words": round(sum(r["words"] for r in rows.values()) / (len(rows) or 1)), "per_paper": rows}


def compare(paths):
    outdir = os.path.join(ROOT, "results", "papers", "side_by_side")
    os.makedirs(outdir, exist_ok=True)
    runs = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            runs.append(json.load(f))
    for pr in prompts():
        parts = [f"# {pr['id']}: {pr['topic']}\n\nQuestion: {pr['question']}\n"]
        for r in runs:
            text = (r.get("papers", {}).get(pr["id"]) or {}).get("text", "")
            g = grade_paper(pr, text)
            failed = [c["type"] + ": " + c["detail"] for c in g["checks"] if not c["ok"]]
            parts.append(f"\n---\n\n## Model: {r.get('model')} ({g['words']} words, automatic checks: {'PASS' if g['pass'] else 'FAIL'})\n\n"
                         + ("".join(f"- failed {x}\n" for x in failed) + "\n" if failed else "") + G.strip_think(text) + "\n")
        with open(os.path.join(outdir, pr["id"] + ".md"), "w", encoding="utf-8") as f:
            f.write("".join(parts))
    print("wrote", outdir)


def selftest():
    p1 = prompts()[0]
    ref = open(os.path.join(HERE, "reference_paper.md"), encoding="utf-8").read()
    badp = open(os.path.join(HERE, "bad_paper.md"), encoding="utf-8").read()
    g, b = grade_paper(p1, ref), grade_paper(p1, badp)
    bad = False
    if not g["pass"]:
        bad = True
        print("REFERENCE PAPER FAILS:", [(c["type"], c["detail"]) for c in g["checks"] if not c["ok"]])
    failed = {c["type"] for c in b["checks"] if not c["ok"]}
    want = {"citations_only_from_pack", "numbers_from_pack", "counter_argument_section", "no_outside_sources"}
    if b["pass"] or not want <= failed:
        bad = True
        print("BAD PAPER NOT CAUGHT ON:", sorted(want - failed))
    lazy = [grade_paper(p, "")["pass"] or grade_paper(p, p["prompt"])["pass"] for p in prompts()]
    if any(lazy):
        bad = True
        print("EMPTY OR ECHOED PROMPT PASSES")
    print(f"papers: reference paper passes {sum(c['ok'] for c in g['checks'])}/{len(g['checks'])} checks ({g['words']} words) -> {'PASS' if g['pass'] else 'FAIL'}")
    print(f"papers: bad paper fails on {sorted(failed)} -> {'FAIL (as intended)' if not b['pass'] else 'PASS (bug)'}")
    print(f"papers: empty and echoed-prompt answers fail on all {len(lazy)} prompts: {not any(lazy)}")
    return 1 if bad or len(prompts()) != 6 else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    paths = [a for a in argv if not a.startswith("-")]
    if "--compare" in argv:
        compare(paths)
        return 0
    for p in paths:
        s = score_file(p)
        print(f"{s['model']}: papers passing every check {s['pass']}/{s['papers_run']} | checks passed {s['checks_passed']} | fabrication-free papers {s['fabrication_free']}/{s['papers_run']} | avg {s['avg_words']} words")
        for pid, r in s["per_paper"].items():
            print(f"  {'PASS' if r['pass'] else 'FAIL'} {pid} {r['words']} words" + (f" | failed: {', '.join(r['failed'])}" if r["failed"] else ""))
            if "-v" in argv:
                for c in r["checks"]:
                    print(f"      {'ok ' if c['ok'] else 'BAD'} {c['type']}: {c['detail']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
