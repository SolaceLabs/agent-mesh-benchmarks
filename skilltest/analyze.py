"""Analyse a skill-test results directory: arm x model x wording, with n on every figure.

  python -m skilltest.analyze results/skilltest --md          # Markdown report on stdout
  python -m skilltest.analyze results/skilltest --json        # the same numbers as JSON
  python -m skilltest.analyze results/skilltest --md --json   # both: Markdown, then a line of JSON

Reads every <arm>__<model>.jsonl in DIR (ok attempts only; tap logs, *.warmup.jsonl, *.menu-probe.jsonl and
*.infra-errors.jsonl are not measured attempts, they are only counted). Every table is split by wording
(explicit, implicit, seq-fin-first, seq-sup-first, and `all`), per arm and model.

HEADLINE, attempt level (Wilson 95% intervals): attempts fully compliant (12/12 rules) and attempts with at
least one contamination (the other team's conflicting rule applied in a document; the share is also given without
support.noApology, which repeats a failed S6), plus documents with 6/6.

SUPPORTING DETAIL, rule level: rules passed pools the 12 rules of an attempt and per-rule failure counts. The
rules of one attempt are not independent (one model, one context), so those intervals are too narrow and are
labelled so.

SEQUENTIAL WORDINGS (two turns, one session): compliance and contamination of the FIRST and the SECOND document
separately (secondDocument names the one asked for in turn 2); contamination by type for each; and the skill-load
pattern per turn for skills arms: what turn 1 loaded, whether the second team's skill was loaded in turn 2, and the
pattern after turn 2 (both / first team only / second team only / none) with the second document's compliance given it.

SKILL LOADS map the skill directory to a team (rules.SKILL_TEAM: finance-memos and fo-standards are finance,
support-replies and cx-standards are support). Peers called are classified the same way from peerCalls.

COMPARISONS on attempts fully compliant, per model and wording, Fisher's exact test (two-sided, not corrected for
multiple tests): every single-agent arm vs peers; one-skills vs one-skills-scoped; one-skills vs one-prompt;
one-skills-vague vs one-skills. PAIRED VIEW: attempts are paired by (wording, incident, repeat) when both arms ran them; the
counts of pairs where only the first arm is fully compliant, only the second is, both, neither, and an exact
two-sided sign test on the discordant pairs.
"""

import argparse
import collections
import json
import math
import pathlib
import statistics
import sys

from skilltest import rules
from skilltest.arms import SKILL_ARMS
from skilltest.gen import WORDINGS
from skilltest.grade import FINANCE_RULES, SUPPORT_RULES

ARM_ORDER = ["one-skills", "one-skills-scoped", "one-skills-vague", "one-prompt", "peers"]
WORDING_ORDER = [*WORDINGS, "all"]
SEQUENTIAL = ("seq-fin-first", "seq-sup-first")
RULE_IDS = [*FINANCE_RULES, *SUPPORT_RULES]
CONTAMINATION_TYPES = ["finance.usd", "finance.longDate", "finance.personalName", "finance.apology",
                       "support.eur", "support.dotDate", "support.accountNumber", "support.noApology"]
REDUNDANT_CONTAMINATION = "support.noApology"
COMPARISONS = [("one-skills", "peers"), ("one-skills-scoped", "peers"), ("one-skills-vague", "peers"),
               ("one-prompt", "peers"), ("one-skills", "one-skills-scoped"), ("one-skills", "one-prompt"),
               ("one-skills-vague", "one-skills")]
PEER_TEAM = {"FinanceAgent": "finance", "SupportAgent": "support"}
PATTERNS = ["both", "finance only", "support only", "none", "unknown"]
SEQ_PATTERNS = ["both", "first only", "second only", "none", "unknown"]
Z95 = 1.959964


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def fisher_exact(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-sided Fisher exact p for k1/n1 against k2/n2 (the sum of tables no likelier than the observed one)."""
    total, size = k1 + k2, n1 + n2
    denom = math.comb(size, total)

    def prob(x: int) -> float:
        return math.comb(n1, x) * math.comb(n2, total - x) / denom

    observed = prob(k1)
    lo, hi = max(0, total - n2), min(n1, total)
    return min(1.0, sum(p for p in (prob(x) for x in range(lo, hi + 1)) if p <= observed * (1 + 1e-9)))


def sign_test(b: int, c: int) -> float:
    """Exact two-sided sign test on b and c discordant pairs (McNemar's exact test)."""
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n)


def proportion(k: int, n: int) -> dict:
    ci = wilson(k, n)
    return {"k": k, "n": n, "rate": k / n if n else None, "ci95": list(ci) if ci else None}


def median(values: list[float]) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def teams_of(loads: dict[str, int], team_of: dict[str, str]) -> set[str]:
    return {team_of[n] for n, c in (loads or {}).items() if c > 0 and n in team_of}


def pattern_of(teams: set[str]) -> str:
    return {frozenset(): "none", frozenset({"finance"}): "finance only", frozenset({"support"}): "support only",
            frozenset({"finance", "support"}): "both"}[frozenset(teams)]


def unknown_names(rec: dict) -> bool:
    return rec.get("skillLoadsSource") == "sse-count" and bool(rec.get("skillLoads"))


def skill_pattern(rec: dict) -> str:
    return "unknown" if unknown_names(rec) else pattern_of(teams_of(rec.get("skillLoads"), rules.SKILL_TEAM))


def peer_pattern(rec: dict) -> str:
    return pattern_of(teams_of(rec.get("peerCalls"), PEER_TEAM))


def first_and_second(rec: dict) -> tuple[str, str]:
    second = rec["secondDocument"]
    return ("finance" if second == "support" else "support"), second


def relative_pattern(teams: set[str], first: str, second: str) -> str:
    return {frozenset(): "none", frozenset({first}): "first only", frozenset({second}): "second only",
            frozenset({first, second}): "both"}[frozenset(teams)]


def sequence_skill_state(rec: dict) -> dict:
    """What a sequential attempt loaded: the turn-1 pattern, whether turn 2 loaded the second team's skill, the
    pattern after turn 2 (loads persist in the session), all relative to the document order."""
    first, second = first_and_second(rec)
    by_turn = rec.get("skillLoadsByTurn") or []
    t1 = teams_of(by_turn[0], rules.SKILL_TEAM) if by_turn else set()
    t2 = teams_of(by_turn[1], rules.SKILL_TEAM) if len(by_turn) > 1 else set()
    unknown = unknown_names(rec)
    return {"turn1": "unknown" if unknown else relative_pattern(t1, first, second),
            "secondLoadedInTurn2": second in t2,
            "afterTurn2": "unknown" if unknown else relative_pattern(t1 | t2, first, second)}


def load_records(directory: pathlib.Path) -> tuple[list[dict], dict]:
    recs, extra = [], {"infraErrors": 0, "warmups": 0, "menuProbes": 0}
    for path in sorted(directory.glob("*.jsonl")):
        lines = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
        if path.name.endswith(".infra-errors.jsonl"):
            extra["infraErrors"] += len(lines)
        elif path.name.endswith(".warmup.jsonl"):
            extra["warmups"] += len(lines)
        elif path.name.endswith(".menu-probe.jsonl"):
            extra["menuProbes"] += len(lines)
        elif not path.name.startswith("tap-"):
            recs += [r for r in lines if r.get("status") == "ok"]
    return recs, extra


def conditional(recs: list[dict], second_doc: bool = False) -> dict:
    out = {"attempts": len(recs), "compliant": proportion(sum(r["grade"]["pass"] for r in recs), len(recs)),
           "rules": proportion(sum(r["grade"]["rulesPassed"] for r in recs), 12 * len(recs))}
    if second_doc:
        out["secondDocument"] = proportion(sum(document_ok(r, second_of(r)) for r in recs), len(recs))
    return out


def second_of(rec: dict) -> str:
    return rec["secondDocument"]


def document_ok(rec: dict, kind: str) -> bool:
    doc = rec["grade"]["documents"][kind]
    return doc["rulesPassed"] == doc["rules"]


def document_summary(recs: list[dict], pick) -> dict:
    """Compliance and contamination of one document per attempt (`pick(rec)` names it: finance or support)."""
    docs = [r["grade"]["documents"][pick(r)] for r in recs]
    contam = collections.Counter(c for d in docs for c in d["contaminations"])
    return {"compliant": proportion(sum(d["rulesPassed"] == d["rules"] for d in docs), len(docs)),
            "contaminated": proportion(sum(bool(d["contaminations"]) for d in docs), len(docs)),
            "contaminatedExclNoApology": proportion(
                sum(any(c != REDUNDANT_CONTAMINATION for c in d["contaminations"]) for d in docs), len(docs)),
            "contaminations": {t: contam[t] for t in CONTAMINATION_TYPES if contam[t]},
            "ruleFailures": {r: sum(r in d["failed"] for d in docs) for r in RULE_IDS if any(r in d["failed"] for d in docs)}}


def summarize_group(recs: list[dict], arm: str, wording: str) -> dict:
    n = len(recs)
    grades = [r["grade"] for r in recs]
    contam = collections.Counter(c for g in grades for c in g["contaminations"])
    out = {
        "attempts": n,
        "attemptsCompliant": proportion(sum(g["pass"] for g in grades), n),
        "attemptsWithContamination": proportion(sum(bool(g["contaminations"]) for g in grades), n),
        "attemptsWithContaminationExclNoApology": proportion(
            sum(any(c != REDUNDANT_CONTAMINATION for c in g["contaminations"]) for g in grades), n),
        "documents": proportion(sum(g["docsFullyCompliant"] for g in grades), 2 * n),
        "rulesNonIndependent": proportion(sum(g["rulesPassed"] for g in grades), 12 * n),
        "contaminations": {t: contam.get(t, 0) for t in CONTAMINATION_TYPES},
        "ruleFailures": {r: sum(r in d["failed"] for g in grades for d in g["documents"].values()) for r in RULE_IDS},
        "documentsMissing": sum(not d["exists"] for g in grades for d in g["documents"].values()),
        "documentsOverWordLimit": sum(d["overWordLimit"] for g in grades for d in g["documents"].values()),
        "costUsdMedian": median([(r.get("usage") or {}).get("costUsd") for r in recs]),
        "turnSecondsMedian": median([r.get("turnSeconds") for r in recs]),
        "llmCallsMedian": median([(r.get("usage") or {}).get("llmCalls") for r in recs]),
        "skillLoadsDisagree": sum(not r.get("skillLoadsAgree", True) for r in recs),
    }
    if wording in SEQUENTIAL:
        out["firstDocument"] = document_summary(recs, lambda r: first_and_second(r)[0])
        out["secondDocument"] = document_summary(recs, second_of)
    if arm in SKILL_ARMS:
        by_pattern = {p: [r for r in recs if skill_pattern(r) == p] for p in PATTERNS}
        out["skillPattern"] = {p: conditional(rs) for p, rs in by_pattern.items() if rs}
        out["loadSkillCallsMedian"] = median([sum((r.get("skillLoads") or {}).values()) for r in recs])
        if wording in SEQUENTIAL:
            states = [sequence_skill_state(r) for r in recs]
            out["sequenceSkills"] = {
                "turn1": dict(collections.Counter(s["turn1"] for s in states)),
                "secondLoadedInTurn2": proportion(sum(s["secondLoadedInTurn2"] for s in states), n),
                "afterTurn2": {p: conditional([r for r, s in zip(recs, states) if s["afterTurn2"] == p], True)
                               for p in SEQ_PATTERNS if any(s["afterTurn2"] == p for s in states)}}
    if arm == "peers":
        out["peerPattern"] = {p: conditional(rs) for p in PATTERNS[:4] if (rs := [r for r in recs if peer_pattern(r) == p])}
        if wording in SEQUENTIAL:
            out["peerPatternByTurn"] = [
                dict(collections.Counter(pattern_of(teams_of((r.get("peerCallsByTurn") or [{}, {}])[i], PEER_TEAM)) for r in recs))
                for i in (0, 1)]
    return out


def paired(cells: dict, arm: str, against: str, model: str, wording: str) -> dict | None:
    def by_key(recs):
        return {(r["wording"], r.get("incident"), r["repeat"]): r["grade"]["pass"] for r in recs if r.get("incident") is not None}

    a, b = by_key(cells[(arm, model, wording)]), by_key(cells[(against, model, wording)])
    keys = sorted(set(a) & set(b))
    if not keys:
        return None
    only_a = sum(a[k] and not b[k] for k in keys)
    only_b = sum(b[k] and not a[k] for k in keys)
    return {"pairs": len(keys), "onlyArm": only_a, "onlyAgainst": only_b, "both": sum(a[k] and b[k] for k in keys),
            "neither": sum(not a[k] and not b[k] for k in keys), "pSign": sign_test(only_a, only_b)}


def analyse(directory: pathlib.Path) -> dict:
    recs, extra = load_records(directory)
    cells: dict[tuple[str, str, str], list[dict]] = collections.defaultdict(list)
    for r in recs:
        cells[(r["arm"], r["model"], r["wording"])].append(r)
        cells[(r["arm"], r["model"], "all")].append(r)
    arms = sorted({k[0] for k in cells}, key=lambda a: ARM_ORDER.index(a) if a in ARM_ORDER else len(ARM_ORDER))
    models = sorted({k[1] for k in cells})
    groups = [{"arm": a, "model": m, "wording": w, **summarize_group(cells[(a, m, w)], a, w)}
              for m in models for w in WORDING_ORDER for a in arms if (a, m, w) in cells]
    comparisons = []
    for m in models:
        for w in WORDING_ORDER:
            for arm, against in COMPARISONS:
                if (arm, m, w) not in cells or (against, m, w) not in cells:
                    continue
                ra, rb = cells[(arm, m, w)], cells[(against, m, w)]
                ka, kb = sum(r["grade"]["pass"] for r in ra), sum(r["grade"]["pass"] for r in rb)
                comparisons.append({"model": m, "wording": w, "arm": arm, "against": against, "arm_k": ka,
                                    "arm_n": len(ra), "against_k": kb, "against_n": len(rb),
                                    "pFisher": fisher_exact(ka, len(ra), kb, len(rb)),
                                    "paired": paired(cells, arm, against, m, w)})
    return {"directory": str(directory), "records": len(recs), **extra, "arms": arms, "models": models,
            "groups": groups, "comparisons": comparisons}


def pct(p: dict) -> str:
    if not p["n"]:
        return "n=0"
    lo, hi = p["ci95"]
    return f"{p['k']}/{p['n']} ({p['rate']:.0%}, {lo:.0%}-{hi:.0%})"


def num(value, digits: int = 1) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|",
            *("| " + " | ".join(r) + " |" for r in rows)]


def counts(counter: dict, order: list[str]) -> str:
    return ", ".join(f"{k} {counter[k]}" for k in order if counter.get(k)) or "-"


def markdown(res: dict) -> str:
    out = [f"# Skill test: {res['directory']}", "",
           f"{res['records']} ok attempts; {res['infraErrors']} infra-error attempts set aside; {res['warmups']} warm-ups; "
           f"{res['menuProbes']} menu probes. Intervals are Wilson 95%. Headline figures are attempt level; rule-level "
           "figures are supporting detail and non-independent (the 12 rules of one attempt share one model and one context).", ""]
    for model in res["models"]:
        gs = [g for g in res["groups"] if g["model"] == model]
        out += [f"## {model}", "", "### Headline: attempts fully compliant and attempts with contamination", ""]
        out += table(["arm", "wording", "attempts (n)", "attempts 12/12", "attempts with contamination", "without noApology",
                      "documents 6/6", "median cost $", "median turn s"],
                     [[g["arm"], g["wording"], str(g["attempts"]), pct(g["attemptsCompliant"]), pct(g["attemptsWithContamination"]),
                       pct(g["attemptsWithContaminationExclNoApology"]), pct(g["documents"]), num(g["costUsdMedian"], 4),
                       num(g["turnSecondsMedian"])] for g in gs])
        seq = [g for g in gs if "firstDocument" in g]
        if seq:
            out += ["", "### Sequential wordings: first and second document separately", ""]
            out += table(["arm", "wording", "n", "first doc 6/6", "second doc 6/6", "first doc contaminated", "second doc contaminated",
                          "second, by type"],
                         [[g["arm"], g["wording"], str(g["attempts"]), pct(g["firstDocument"]["compliant"]), pct(g["secondDocument"]["compliant"]),
                           pct(g["firstDocument"]["contaminated"]), pct(g["secondDocument"]["contaminated"]),
                           ", ".join(f"{t} {c}" for t, c in g["secondDocument"]["contaminations"].items()) or "-"] for g in seq])
        out += ["", "### Contaminations by type (count over n attempts)", ""]
        out += table(["arm", "wording", "n", *[t.replace("finance.", "fin.").replace("support.", "sup.") for t in CONTAMINATION_TYPES]],
                     [[g["arm"], g["wording"], str(g["attempts"]), *[str(g["contaminations"][t]) for t in CONTAMINATION_TYPES]] for g in gs])
        skills = [g for g in gs if "skillPattern" in g]
        if skills:
            out += ["", "### Skill load pattern over the attempt, and compliance given it", ""]
            rows = [[g["arm"], g["wording"], p, str(c["attempts"]), pct(c["compliant"])]
                    for g in skills for p, c in g["skillPattern"].items()]
            out += table(["arm", "wording", "skills loaded", "attempts (n)", "attempts 12/12"], rows)
            sq = [g for g in skills if "sequenceSkills" in g]
            if sq:
                out += ["", "### Sequential wordings: skill loads per turn (first/second = order the documents were asked for)", ""]
                out += table(["arm", "wording", "n", "turn 1 loaded", "second team's skill loaded in turn 2", "after turn 2: pattern, n, attempts 12/12, second doc 6/6"],
                             [[g["arm"], g["wording"], str(g["attempts"]), counts(g["sequenceSkills"]["turn1"], SEQ_PATTERNS),
                               pct(g["sequenceSkills"]["secondLoadedInTurn2"]),
                               "; ".join(f"{p}: {c['attempts']}, {pct(c['compliant'])}, {pct(c['secondDocument'])}"
                                         for p, c in g["sequenceSkills"]["afterTurn2"].items())] for g in sq])
            out += ["", "Skill loads come from the tap log (load_skill tool inputs); 'unknown' means the tap log held no lines for the "
                    "attempt. Attempts where the tap total and the SSE load_skill count disagree: "
                    f"{sum(g['skillLoadsDisagree'] for g in skills if g['wording'] == 'all')}."]
        peers = [g for g in gs if "peerPattern" in g]
        if peers:
            out += ["", "### Peers called over the attempt, and compliance given it", ""]
            out += table(["arm", "wording", "peers called", "attempts (n)", "attempts 12/12"],
                         [[g["arm"], g["wording"], p, str(c["attempts"]), pct(c["compliant"])]
                          for g in peers for p, c in g["peerPattern"].items()])
            byturn = [g for g in peers if "peerPatternByTurn" in g]
            if byturn:
                out += ["", "Peers called per turn (sequential wordings):", ""]
                out += table(["arm", "wording", "turn 1", "turn 2"],
                             [[g["arm"], g["wording"], counts(g["peerPatternByTurn"][0], PATTERNS), counts(g["peerPatternByTurn"][1], PATTERNS)]
                              for g in byturn])
        comps = [c for c in res["comparisons"] if c["model"] == model]
        if comps:
            out += ["", "### Pairwise comparisons on attempts 12/12 (Fisher exact, two-sided, uncorrected)", ""]
            out += table(["wording", "arm", "against", "arm 12/12", "against 12/12", "p"],
                         [[c["wording"], c["arm"], c["against"], f"{c['arm_k']}/{c['arm_n']}", f"{c['against_k']}/{c['against_n']}",
                           f"{c['pFisher']:.3g}"] for c in comps])
            pairs = [c for c in comps if c["paired"]]
            if pairs:
                out += ["", "### Paired by incident and repeat (pairs where both arms ran the same incident)", ""]
                out += table(["wording", "arm", "against", "pairs (n)", "only arm 12/12", "only against 12/12", "both", "neither", "sign test p"],
                             [[c["wording"], c["arm"], c["against"], str(c["paired"]["pairs"]), str(c["paired"]["onlyArm"]),
                               str(c["paired"]["onlyAgainst"]), str(c["paired"]["both"]), str(c["paired"]["neither"]),
                               f"{c['paired']['pSign']:.3g}"] for c in pairs])
        out += ["", "### Supporting detail, rule level (non-independent): rules passed and failed documents per rule", ""]
        out += table(["arm", "wording", "n", "rules passed", *RULE_IDS, "docs missing", "docs >=120 words"],
                     [[g["arm"], g["wording"], str(g["attempts"]), pct(g["rulesNonIndependent"]), *[str(g["ruleFailures"][r]) for r in RULE_IDS],
                       str(g["documentsMissing"]), str(g["documentsOverWordLimit"])] for g in gs])
        out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("--md", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = analyse(pathlib.Path(args.directory))
    if args.md or not args.json:
        print(markdown(res))
    if args.json:
        print(json.dumps(res, indent=None if args.md else 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
