#!/usr/bin/env python3
"""Deterministic grader for suite100 (stdlib only, Python 3.10+).

usage:
  grade.py --selftest                 references must pass, wrong answers must fail, lazy answers must fail
  grade.py results/<model>.json       print pass/fail per scenario (use -v for per-check detail)

Every check is a dict {"type": <primitive>, ...}. Any check may carry
"section": {"after": regex, "before": regex} to grade only that part of the answer.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
F = re.I | re.M | re.S

# ---------------------------------------------------------------- text helpers


def strip_think(text):
    text = text or ""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    text = re.sub(r"<think>.*\Z", "", text, flags=re.S | re.I)  # unclosed block
    return text.strip()


def words(text):
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9'’\-./%:]*", text)


def nonempty_lines(text):
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def unmark(s):
    """Remove markdown decoration so '**L01**: `OK`' reads 'L01: OK'."""
    s = re.sub(r"[*`]+|(?<!\w)_+|_+(?!\w)", "", s)
    s = re.sub(r"^\s*(?:[-•>#]+|\d+[.)])\s+", "", s)
    return s.strip()


def norm_text(s):
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-").replace("→", "->").replace("×", "x").replace("\\to", "->")
    s = s.replace(" ", " ")
    s = re.sub(r"\[([^\]]*)\]\((?:[^)]*)\)", r"\1", s)  # markdown links -> text
    s = re.sub(r"[*`_#>$\\]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


NUM_RE = re.compile(r"\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")


def norm_num(tok):
    tok = tok.replace(",", "")
    try:
        v = float(tok)
    except ValueError:
        return tok
    if v == int(v):
        return str(int(v))
    return repr(round(v, 6)).rstrip("0").rstrip(".")


def numbers_in(text, skip_list_markers=True):
    if skip_list_markers:
        text = re.sub(r"(?m)^\s*\d+[.)]\s+", " ", text)
    text = re.sub(r"(?<=\d):00\b", "", text)  # "2:00 pm" is the same fact as "2 pm"
    return [norm_num(t) for t in NUM_RE.findall(text)]


def to_float(s):
    """First number in the text; if the text shows working ("22.50 + 5.99 = 28.49") the number after the last '='."""
    s = str(s)
    if "=" in s and NUM_RE.search(s.rsplit("=", 1)[1]):
        s = s.rsplit("=", 1)[1]
    m = NUM_RE.search(s)
    return float(m.group(0).replace(",", "")) if m else None


def tmin(s):
    h, m = str(s).split(":")
    return int(h) * 60 + int(m)


def extract_json(text):
    """Return parsed JSON from the answer (fenced block, whole text, or widest bracket span)."""
    cands = [m.group(1) for m in re.finditer(r"```(?:json)?\s*(.*?)```", text, re.S)]
    cands.append(text)
    spans = []
    for opener, closer in (("[", "]"), ("{", "}")):
        i, j = text.find(opener), text.rfind(closer)
        if i != -1 and j > i:
            spans.append((i, text[i:j + 1]))
    cands += [sp for _, sp in sorted(spans)]  # outermost structure first
    for c in cands:
        try:
            return True, json.loads(c.strip())
        except Exception:
            continue
    return False, None


def jpath(obj, path):
    cur = obj
    for part in [p for p in path.split(".") if p != ""]:
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except Exception:
                return False, None
        elif isinstance(cur, dict):
            if part not in cur:
                return False, None
            cur = cur[part]
        else:
            return False, None
    return True, cur


# ---------------------------------------------------------------- primitives
# each returns (ok: bool, detail: str)

def c_word_count(t, c, sc):
    n = len(words(t))
    return c.get("min", 0) <= n <= c.get("max", 10 ** 9), f"{n} words (want {c.get('min', 0)}-{c.get('max', 'inf')})"


def c_char_count(t, c, sc):
    n = len(t)
    return c.get("min", 0) <= n <= c.get("max", 10 ** 9), f"{n} chars"


def c_line_count(t, c, sc):
    # code-fence lines do not count, and two spare lines (a short preamble or closing remark) are tolerated
    n = len([x for x in nonempty_lines(t) if not re.fullmatch(r"`{3,}\w*", x)])
    slack = c.get("slack", 2)
    return c.get("min", 0) <= n <= c.get("max", 10 ** 9) + slack, f"{n} non-empty lines (max {c.get('max', 'inf')} + {slack} spare)"


def c_sentence_count(t, c, sc):
    body = re.sub(r"\b([ap])\.m\.?", r"\1m", t, flags=re.I)
    body = re.sub(r"\b(?:e\.g|i\.e|vs|Dr|Mr|Ms|Mrs|Prof|etc|St|No|approx)\.", lambda m: m.group(0)[:-1], body)
    body = re.sub(r"(\d)\.(\d)", r"\1\2", body)
    n = len([s for s in re.split(r"[.!?]+(?:\s+|$)", body) if re.search(r"[A-Za-z]", s)])
    return c.get("min", 0) <= n <= c.get("max", 10 ** 9), f"{n} sentences"


def c_paragraph_count(t, c, sc):
    n = len([p for p in re.split(r"\n\s*\n", t) if len(words(p)) >= c.get("min_words", 1)])
    return c.get("min", 0) <= n <= c.get("max", 10 ** 9), f"{n} paragraphs"


BULLET = r"^\s*(?:[-*•]|\d+[.)])\s+\S"


def c_bullet_count(t, c, sc):
    n = len(re.findall(c.get("pattern", BULLET), t, re.M))
    return c.get("min", 0) <= n <= c.get("max", 10 ** 9), f"{n} bullets"


def c_must_contain(t, c, sc):
    miss = [p for p in c["patterns"] if not re.search(p, t, F)]
    return not miss, "all present" if not miss else f"missing: {miss}"


def c_must_contain_any(t, c, sc):
    hits = [p for p in c["patterns"] if re.search(p, t, F)]
    need = c.get("min", 1)
    return len(hits) >= need, f"{len(hits)} of {len(c['patterns'])} alternatives (need {need})"


def c_must_not_contain(t, c, sc):
    hits = []
    for p in c["patterns"]:
        m = re.search(p, t, F)
        if m:
            hits.append(m.group(0)[:40])
    return not hits, "none present" if not hits else f"forbidden: {hits}"


def c_contains_count(t, c, sc):
    n = len(re.findall(c["pattern"], t, F))
    return c.get("min", 0) <= n <= c.get("max", 10 ** 9), f"{n} matches"


def c_starts_with(t, c, sc):
    return bool(re.match(c["pattern"], t.lstrip(), re.I | re.S)), "start"


def c_ends_with(t, c, sc):
    return bool(re.search("(?:" + c["pattern"] + r")\s*\Z", t.rstrip(), re.I | re.S)), "end"


def c_ends_with_question(t, c, sc):
    body = re.sub(r"[\s*_`\"'”’)]+\Z", "", t)
    if c.get("allow_signoff", True):
        # a short sign-off after the question ("Thanks, Adam") is allowed
        lines = nonempty_lines(body)
        while len(lines) > 1 and len(words(lines[-1])) <= 4 and "?" not in lines[-1]:
            lines.pop()
        body = lines[-1] if lines else ""
        body = re.sub(r"[\s*_`\"'”’)]+\Z", "", body)
    return body.endswith("?"), "ends with ?" if body.endswith("?") else "does not end with a question"


def c_line_format(t, c, sc):
    lines = [x for x in nonempty_lines(t) if not re.fullmatch(r"`{3,}\w*", x)]
    if c.get("unmark", True):
        lines = [unmark(x) for x in lines]
    if c.get("skip"):
        lines = [x for x in lines if not re.search(c["skip"], x, re.I)]
    rx = re.compile(c["regex"], re.I)
    good = [x for x in lines if rx.search(x)]
    bad = [x for x in lines if not rx.search(x)]
    ok = c.get("min_lines", 1) <= len(good) <= c.get("max_lines", 10 ** 9)
    if not c.get("allow_other", False) and len(bad) > c.get("max_other", 0):
        ok = False
    return ok, f"{len(good)} matching, {len(bad)} other" + (f" e.g. {bad[0][:50]!r}" if bad else "")


def c_each_line_max_words(t, c, sc):
    lines = nonempty_lines(t)
    if c.get("only"):
        lines = [x for x in lines if re.search(c["only"], x, re.I)]
    lines = [unmark(x) for x in lines]
    over = [x for x in lines if len(words(x)) > c["max"]]
    return not over, "ok" if not over else f"{len(over)} lines over {c['max']} words"


def c_numbers_subset_of_source(t, c, sc):
    src = set(numbers_in(sc.get("prompt", ""), skip_list_markers=False))
    src |= {norm_num(str(a)) for a in c.get("allowed", [])}
    small = c.get("allow_small", 3)  # 0-3 are counts and list positions, never treated as fabricated
    unknown = []
    for n in numbers_in(t):
        if n in src:
            continue
        try:
            if float(n) == int(float(n)) and int(float(n)) <= small:
                continue
        except ValueError:
            pass
        unknown.append(n)
    unknown = sorted(set(unknown))
    return len(unknown) <= c.get("max_unknown", 0), "all numbers come from the source" if not unknown else f"not in source: {unknown[:8]}"


STOP_NAMES = set("""i i'm i'd i've i'll hi hello hey dear best regards thanks thank sincerely cheers subject re mr ms mrs dr
prof professor january february march april may june july august september october november december monday tuesday
wednesday thursday friday saturday sunday ai ml phd cv ok us usa missing need tbd n/a na the a an and or but if so to of in on
for with at by from as is are was it this that these those we you he she they my your our his her their please also
looking kind warm warmly all yours respectfully team sir madam note ps p.s projects project experience summary
skills education unknown none""".split())


def c_names_subset_of_source(t, c, sc):
    src_tokens = set()
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9'’]*", sc.get("prompt", "")):
        src_tokens.add(tok.lower().replace("’", "'"))
    allowed = {a.lower() for a in c.get("allowed", [])} | STOP_NAMES
    unknown = []
    body = re.sub(r"[*_`#]", "", t)
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9'’]*", body):
        tok = m.group(0)
        if not (tok[0].isupper() or re.search(r"[a-z][A-Z]", tok)):
            continue
        before = body[:m.start()].rstrip(" \t\"'“‘(")
        # sentence-initial / line-initial / after a bullet or colon: capital means nothing
        if not before or before[-1] in ".!?:\n;•-–—|/" or re.search(r"(?:^|\n)\s*(?:\d+[.)])$", before):
            continue
        low = tok.lower().replace("’", "'")
        base = re.sub(r"'s$", "", low)
        if low in src_tokens or base in src_tokens or low in allowed or base in allowed:
            continue
        if base.endswith("s") and base[:-1] in src_tokens:
            continue
        unknown.append(tok)
    unknown = sorted(set(unknown))
    return len(unknown) <= c.get("max_unknown", 0), "all names come from the source" if not unknown else f"not in source: {unknown[:8]}"


def c_quotes_verbatim(t, c, sc):
    src = norm_text(sc.get("prompt", ""))
    min_len = c.get("min_len", 15)
    spans = re.findall(r"[\"“]([^\"“”\n]{%d,}?)[\"”]" % min_len, t)
    bad, good = [], 0
    for sp in spans:
        pieces = [p for p in re.split(r"\s*(?:\.\.\.|…|\[\.\.\.\]|\[…\])\s*", sp) if len(p.strip()) >= 8]
        ok = bool(pieces)
        for p in pieces:
            q = norm_text(p).strip(" .,;:!?\"'")
            if q not in src:
                ok = False
        if ok:
            good += 1
        else:
            bad.append(sp[:50])
    ok = not bad and c.get("min_quotes", 1) <= good <= c.get("max_quotes", 10 ** 9)
    return ok, f"{good} verbatim quotes, {len(bad)} not found in source" + (f": {bad[:2]}" if bad else "")


def _norm_item(s, c):
    s = unmark(str(s)).strip().strip(".,;:")
    s = re.sub(r"^\$\s+", "", s)
    if c.get("basename"):
        s = s.rsplit("/", 1)[-1]
    if c.get("normalize", "lower") == "lower":
        s = s.lower()
    s = s.replace("’", "'")
    return re.sub(r"\s+", " ", s)


def _extract_items(t, c):
    if c.get("extract", "lines") == "lines":
        return [x for x in (unmark(l) for l in nonempty_lines(t)) if x]
    out = []
    for m in re.finditer(c["extract"], t, re.I | re.M):
        out.append(m.group(1) if m.groups() else m.group(0))
    return out


def c_set_match(t, c, sc):
    got = {_norm_item(x, c) for x in _extract_items(t, c)}
    got.discard("")
    exp = {_norm_item(x, c) for x in c["expected"]}
    tp = len(got & exp)
    prec = tp / len(got) if got else (1.0 if not exp else 0.0)
    rec = tp / len(exp) if exp else (1.0 if not got else 0.0)
    ok = prec >= c.get("min_precision", 1.0) and rec >= c.get("min_recall", 1.0)
    if not exp:
        ok = not got
    extra = sorted(got - exp)[:4]
    miss = sorted(exp - got)[:4]
    return ok, f"precision {prec:.2f} recall {rec:.2f} ({tp}/{len(exp)} found, {len(got - exp)} extra)" + (f" missing {miss}" if miss else "") + (f" extra {extra}" if extra else "")


def c_sequence_match(t, c, sc):
    if c.get("from_json"):
        ok, obj = extract_json(t)
        if not ok or not isinstance(obj, list):
            return False, "no JSON array found"
        got = [_norm_item(x, c) for x in obj]
    else:
        got = [_norm_item(x, c) for x in _extract_items(t, c)]
    exp = [_norm_item(x, c) for x in c["expected"]]
    if c.get("ignore_extra", False):
        seen, d = set(), []
        for g in got:
            if g not in seen and g in set(exp):
                seen.add(g)
                d.append(g)
        got = d
    return got == exp, "order correct" if got == exp else f"got {got[:12]}"


def _value_ok(val, exp, mode, c):
    val = val.strip()
    if mode == "regex":
        return bool(re.search(exp, val, re.I))
    if mode == "number":
        v = to_float(val)
        return v is not None and abs(v - float(exp)) <= c.get("tol", 0.01)
    if mode == "range":
        nums = [float(x.replace(",", "")) for x in NUM_RE.findall(val)]
        if not nums:
            return False
        v = nums[0]
        if c.get("integer") and v != int(v):
            return False
        return exp[0] - 1e-9 <= v <= exp[1] + 1e-9
    a = re.sub(r"[\s_\-]+", " ", val.lower()).strip(" .")
    a = re.sub(r"^unsupported", "not supported", a)
    b = re.sub(r"[\s_\-]+", " ", str(exp).lower()).strip(" .")
    if mode == "prefix":
        return a.startswith(b)
    return a == b


def c_keyed_lines(t, c, sc):
    rx = re.compile(c["line_regex"], re.I)
    got = {}
    for ln in nonempty_lines(t):
        if ln.startswith("|") and ln.count("|") >= 3:  # a markdown table row "| key | value |" reads as "key: value"
            cells = [x.strip() for x in ln.strip("|").split("|")]
            ln = cells[0] + ": " + " | ".join(cells[1:])
        m = rx.search(unmark(ln) if c.get("unmark", True) else ln)
        if m:
            got.setdefault(m.group(1).strip().upper(), m.group(2))
    exp = {k.upper(): v for k, v in c["expected"].items()}
    mode = c.get("mode", "exact")
    right = [k for k, v in exp.items() if k in got and _value_ok(got[k], v, mode, c)]
    forbid = c.get("forbid", {})
    for k, pat in forbid.items():
        if k.upper() in got and re.search(pat, got[k.upper()], re.I) and k.upper() in right:
            right.remove(k.upper())
    acc = len(right) / len(exp) if exp else 1.0
    extra = [k for k in got if k not in exp]
    ok = acc >= c.get("min_accuracy", 1.0) and len(extra) <= c.get("max_extra", 0)
    wrong = sorted(set(exp) - set(right))[:6]
    return ok, f"{len(right)}/{len(exp)} keys right, {len(extra)} unexpected keys" + (f"; wrong or missing: {wrong}" if wrong else "")


def c_keyed_sum(t, c, sc):
    rx = re.compile(c["line_regex"], re.I)
    total, n = 0.0, 0
    for ln in nonempty_lines(t):
        m = rx.search(unmark(ln))
        if m and m.group(1).strip().upper() not in {x.upper() for x in c.get("exclude", [])}:
            v = to_float(m.group(2))
            if v is not None:
                total += v
                n += 1
    ok = n >= c.get("min_lines", 1) and abs(total - c["equals"]) <= c.get("tol", 0.01)
    return ok, f"sum of {n} lines = {total:g} (want {c['equals']})"


def c_json_valid(t, c, sc):
    ok, obj = extract_json(t)
    if ok and c.get("root") == "array":
        ok = isinstance(obj, list)
    if ok and c.get("root") == "object":
        ok = isinstance(obj, dict)
    return ok, "valid JSON" if ok else "no valid JSON found"


def _field_ok(val, spec):
    ty = spec.get("type")
    types = {"string": str, "number": (int, float), "array": list, "object": dict, "bool": bool}
    if spec.get("is_null"):
        return val is None or (isinstance(val, str) and re.fullmatch(r"\s*(null|none|unknown|n/?a|not (stated|given|specified|provided|reported|mentioned))?\s*", val, re.I) is not None)
    if ty == "number" and isinstance(val, bool):
        return False
    if ty and not isinstance(val, types[ty]):
        return False
    if "equals" in spec:
        if isinstance(spec["equals"], (int, float)) and not isinstance(spec["equals"], bool):
            v = val if isinstance(val, (int, float)) else to_float(val)
            if v is None or abs(v - spec["equals"]) > spec.get("tol", 1e-9):
                return False
        elif str(val).strip().lower() != str(spec["equals"]).strip().lower():
            return False
    s = json.dumps(val, ensure_ascii=False) if not isinstance(val, str) else val
    if "regex" in spec and not re.search(spec["regex"], s, F):
        return False
    if "not_regex" in spec and re.search(spec["not_regex"], s, F):
        return False
    if "all_regex" in spec and not all(re.search(p, s, F) for p in spec["all_regex"]):
        return False
    if "one_of" in spec and str(val).strip().lower() not in [str(x).lower() for x in spec["one_of"]]:
        return False
    if "min" in spec or "max" in spec:
        v = val if isinstance(val, (int, float)) else to_float(val)
        if v is None or not (spec.get("min", -1e18) <= v <= spec.get("max", 1e18)):
            return False
    if "min_len" in spec or "max_len" in spec:
        try:
            n = len(val)
        except TypeError:
            return False
        if not (spec.get("min_len", 0) <= n <= spec.get("max_len", 10 ** 9)):
            return False
    if "max_words" in spec and len(words(s)) > spec["max_words"]:
        return False
    return True


def c_json_fields(t, c, sc):
    ok, obj = extract_json(t)
    if not ok:
        return False, "no valid JSON found"
    bad = []
    for path, spec in c["fields"].items():
        found, val = jpath(obj, path)
        if not found:
            if not spec.get("optional"):
                bad.append(f"{path} (absent)")
            continue
        if not _field_ok(val, spec):
            bad.append(f"{path}={json.dumps(val, ensure_ascii=False)[:40]}")
    if c.get("keys_exact") is not None and isinstance(obj, dict):
        if set(obj) != set(c["keys_exact"]):
            bad.append(f"keys {sorted(obj)}")
    return not bad, "all fields ok" if not bad else f"bad fields: {bad[:5]}"


def c_json_map(t, c, sc):
    ok, obj = extract_json(t)
    if not ok:
        return False, "no valid JSON found"
    found, arr = jpath(obj, c.get("path", ""))
    if isinstance(arr, dict) and not c.get("key_field"):
        got = {str(k).upper(): v for k, v in arr.items()}
    elif isinstance(arr, list):
        got = {}
        for it in arr:
            if isinstance(it, dict) and c["key_field"] in it:
                got.setdefault(str(it[c["key_field"]]).strip().upper(), it.get(c.get("value_field")))
    else:
        return False, "JSON has the wrong shape"
    exp = {k.upper(): v for k, v in c["expected"].items()}
    mode = c.get("mode", "exact")
    right = 0
    for k, v in exp.items():
        if k in got:
            if v is None:
                right += got[k] is None or str(got[k]).strip().lower() in ("", "null", "unknown", "none", "n/a")
            elif got[k] is not None and _value_ok(str(got[k]), v, mode, c):
                right += 1
    extra = [k for k in got if k not in exp]
    acc = right / len(exp) if exp else 1.0
    ok = acc >= c.get("min_accuracy", 1.0) and len(extra) <= c.get("max_extra", 0)
    if not exp:
        ok = not got
    return ok, f"{right}/{len(exp)} entries right, {len(extra)} unexpected"


def c_max_hashtags(t, c, sc):
    n = len(re.findall(r"(?<![\w&])#[A-Za-z]\w*", t))
    return c.get("min", 0) <= n <= c.get("max", 0), f"{n} hashtags (want {c.get('min', 0)}-{c.get('max', 0)})"


EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF⭐⭕⌚⌛⏩-⏳⤴⤵〰️‍]")


def c_no_emoji(t, c, sc):
    m = EMOJI.findall(t)
    return not m, "no emoji" if not m else f"{len(m)} emoji"


PLACEHOLDER = [
    r"\[[^\]\n]{0,60}\](?!\()",                      # [Your Name], [Project 1 Name], [date] ... (not markdown links)
    r"\{\{[^}\n]*\}\}", r"<\s*(?:insert|your|name|date|company|recipient)[^>\n]*>",
    r"_{4,}", r"\bX{3,}\b", r"lorem ipsum", r"\b(?:your|recipient'?s?|company|professor'?s?) name\b(?! is)",
]


def c_no_placeholders(t, c, sc):
    allow = c.get("allow")
    hits = []
    for p in PLACEHOLDER:
        for m in re.finditer(p, t, re.I):
            if allow and re.search(allow, m.group(0), re.I):
                continue
            hits.append(m.group(0)[:30])
    return not hits, "no placeholders" if not hits else f"placeholders: {hits[:4]}"


def c_order(t, c, sc):
    pos = []
    for p in c["patterns"]:
        m = re.search(p, t, F)
        if not m:
            return False, f"not found: {p}"
        pos.append(m.start())
    return pos == sorted(pos) and len(set(pos)) == len(pos), "in order" if pos == sorted(pos) else "out of order"


def c_number_answer(t, c, sc):
    if c.get("pattern"):
        m = re.search(c["pattern"], t, F)
        v = to_float(m.group(1)) if m else None
    else:
        nums = NUM_RE.findall(t)
        v = float(nums[-1].replace(",", "")) if nums else None
    ok = v is not None and abs(v - c["expect"]) <= c.get("tol", 0.01)
    return ok, f"got {v}, want {c['expect']}"


def c_schedule(t, c, sc):
    """Validate a free-form plan: lines like 'Mon 14:00-15:30 | Task'. Many answers can be right."""
    rx = re.compile(c["line_regex"], re.I)
    blocks, problems = [], []
    for ln in nonempty_lines(t):
        m = rx.search(unmark(ln))
        if not m:
            continue
        gd = m.groupdict()
        day = (gd.get("day") or "Day")[:3].title()
        try:
            s, e = tmin(gd["start"]), tmin(gd["end"])
        except Exception:
            continue
        blocks.append((day, s, e, gd.get("label", "").strip()))
        if e <= s:
            problems.append(f"{ln[:30]}: ends before it starts")
    if len(blocks) < c.get("min_blocks", 1):
        return False, f"only {len(blocks)} schedule lines parsed"
    if len(blocks) > c.get("max_blocks", 60):
        problems.append("too many blocks")
    days = [d[:3].title() for d in c.get("days", [])]
    win = c.get("window")
    for d, s, e, lab in blocks:
        if days and d not in days:
            problems.append(f"{d} is not an allowed day")
        if win and (s < tmin(win[0]) or e > tmin(win[1])):
            problems.append(f"{lab[:20]} outside {win[0]}-{win[1]}")
    busy = [((b[0][:3].title(), tmin(b[1]), tmin(b[2])) if len(b) == 3 else ("Day", tmin(b[0]), tmin(b[1]))) for b in c.get("busy", [])]
    skip_busy = c.get("busy_label")  # blocks that merely restate a fixed commitment
    mine = [b for b in blocks if not (skip_busy and re.search(skip_busy, b[3], re.I))]
    for d, s, e, lab in mine:
        for bd, bs, be in busy:
            if d == bd and s < be and bs < e:
                problems.append(f"{lab[:20]} overlaps a fixed commitment")
    if c.get("no_overlap", True):
        srt = sorted(mine)
        for a, b in zip(srt, srt[1:]):
            if a[0] == b[0] and b[1] < a[2]:
                problems.append(f"{a[3][:15]} overlaps {b[3][:15]}")
    gap = c.get("min_gap")
    if gap:
        srt = sorted(mine)
        for a, b in zip(srt, srt[1:]):
            if a[0] == b[0] and 0 <= b[1] - a[2] < gap and b[1] >= a[2]:
                problems.append(f"gap under {gap} min before {b[3][:15]}")
    if c.get("max_minutes_per_day"):
        per = {}
        for d, s, e, lab in mine:
            per[d] = per.get(d, 0) + e - s
        for d, v in per.items():
            if v > c["max_minutes_per_day"]:
                problems.append(f"{d} has {v} min")
    order_days = days or ["Day"]
    for pat, spec in c.get("tasks", {}).items():
        tb = [b for b in mine if re.search(pat, b[3], re.I)]
        total = sum(e - s for _, s, e, _ in tb)
        if "minutes" in spec and total != spec["minutes"]:
            problems.append(f"{pat}: {total} min, want {spec['minutes']}")
        if total < spec.get("min_minutes", 0):
            problems.append(f"{pat}: {total} min, want >= {spec['min_minutes']}")
        if "max_minutes" in spec and total > spec["max_minutes"]:
            problems.append(f"{pat}: {total} min, want <= {spec['max_minutes']}")
        if "max_block" in spec and any(e - s > spec["max_block"] for _, s, e, _ in tb):
            problems.append(f"{pat}: a block is longer than {spec['max_block']} min")
        if "min_days" in spec and len({b[0] for b in tb}) < spec["min_days"]:
            problems.append(f"{pat}: needs {spec['min_days']} different days")
        if "count" in spec and len(tb) != spec["count"]:
            problems.append(f"{pat}: {len(tb)} blocks, want {spec['count']}")
        if "by" in spec and tb:
            by = spec["by"]
            lim = (order_days.index(by[0][:3].title()), tmin(by[1])) if len(by) == 2 else (0, tmin(by[0]))
            for d, s, e, _ in tb:
                if (order_days.index(d) if d in order_days else 99, e) > lim:
                    problems.append(f"{pat}: finishes after its deadline")
        if "window" in spec:
            for d, s, e, _ in tb:
                if s < tmin(spec["window"][0]) or e > tmin(spec["window"][1]):
                    problems.append(f"{pat}: outside {spec['window'][0]}-{spec['window'][1]}")
        if "after" in spec:
            ta = [b for b in mine if re.search(spec["after"], b[3], re.I)]
            if ta and tb:
                last = max((order_days.index(b[0]) if b[0] in order_days else 0, b[2]) for b in ta)
                first = min((order_days.index(b[0]) if b[0] in order_days else 0, b[1]) for b in tb)
                if first < last:
                    problems.append(f"{pat}: must come after {spec['after']}")
        if spec.get("absent") and tb:
            problems.append(f"{pat}: must not be scheduled")
    problems = sorted(set(problems))
    return not problems, "plan satisfies every constraint" if not problems else "; ".join(problems[:4])


PRIMS = {k[2:]: v for k, v in list(globals().items()) if k.startswith("c_")}


# ---------------------------------------------------------------- grading

def section_of(text, sec):
    start, end = 0, len(text)
    if sec.get("after"):
        m = re.search(sec["after"], text, F)
        if not m:
            return None
        start = m.end()
    if sec.get("before"):
        m = re.search(sec["before"], text[start:], F)
        if m:
            end = start + m.start()
        elif sec.get("before_required"):
            return None
    return text[start:end].strip()


def run_check(text, check, scenario):
    fn = PRIMS[check["type"]]
    t = text
    if check.get("scope") == "last_line":
        t = ([x for x in nonempty_lines(text) if not re.fullmatch(r"`{3,}\w*", x)] or [""])[-1]
    if "section" in check:
        t = section_of(text, check["section"])
        if t is None:
            return False, "section not found"
    try:
        return fn(t, check, scenario)
    except Exception as e:  # a malformed answer must fail, never crash the grader
        return False, f"check error: {type(e).__name__}: {e}"


def grade(scenario, answer):
    text = strip_think(answer)
    details = []
    if not text:
        return {"pass": False, "checks": [{"type": "non_empty", "ok": False, "detail": "empty answer"}]}
    head = re.sub(r"\s+", " ", scenario.get("prompt", ""))[:160]
    if head and head in re.sub(r"\s+", " ", text):
        details.append({"type": "no_prompt_echo", "ok": False, "detail": "the answer repeats the prompt"})
    for chk in scenario["checks"]:
        ok, detail = run_check(text, chk, scenario)
        details.append({"type": chk["type"], "ok": bool(ok), "detail": detail, **({"note": chk["note"]} if "note" in chk else {})})
    return {"pass": all(d["ok"] for d in details), "checks": details}


def load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


def selftest():
    scenarios = load("scenarios.json")
    ref, wrong = load("reference.json"), load("wrong.json")
    rp = wf = e_fail = p_fail = 0
    bad = False
    for sc in scenarios:
        sid = sc["id"]
        r = grade(sc, ref[sid])
        w = grade(sc, wrong[sid])
        rp += r["pass"]
        wf += not w["pass"]
        e_fail += not grade(sc, "")["pass"]
        p_fail += not grade(sc, sc["prompt"])["pass"]
        if not r["pass"]:
            bad = True
            print(f"REFERENCE FAILS {sid}: " + "; ".join(f"{d['type']}: {d['detail']}" for d in r["checks"] if not d["ok"]))
        if w["pass"]:
            bad = True
            print(f"WRONG ANSWER PASSES {sid}")
    n = len(scenarios)
    cats = {}
    for sc in scenarios:
        cats[sc["category"]] = cats.get(sc["category"], 0) + 1
    print("scenarios:", n, "|", ", ".join(f"{k} {v}" for k, v in cats.items()), "| missing-facts traps:", sum(1 for s in scenarios if s.get("trap")))
    print(f"{rp}/{n} references pass")
    print(f"{wf}/{n} wrong answers fail")
    print(f"lazy model: empty answer fails {e_fail}/{n}, prompt echoed back fails {p_fail}/{n}")
    return 1 if bad or not n or e_fail * 100 < n * 95 or p_fail * 100 < n * 95 else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    verbose = "-v" in argv
    paths = [a for a in argv if not a.startswith("-")]
    if not paths:
        print(__doc__)
        return 2
    scenarios = {s["id"]: s for s in load("scenarios.json")}
    for p in paths:
        with open(p, encoding="utf-8") as f:
            res = json.load(f)
        items = res.get("results", {})
        passed = 0
        for sid, sc in scenarios.items():
            if sid not in items:
                continue
            g = grade(sc, items[sid].get("text") or "")
            passed += g["pass"]
            print(f"{'PASS' if g['pass'] else 'FAIL'} {sid}")
            if verbose or not g["pass"]:
                for d in g["checks"]:
                    if verbose or not d["ok"]:
                        print(f"     {'ok ' if d['ok'] else 'BAD'} {d['type']}: {d['detail']}")
        print(f"{res.get('model', p)}: {passed}/{len(items)} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
