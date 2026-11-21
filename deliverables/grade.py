"""Grade a deliverable against its ground truth.

What counts as delivered is what the user received:
  reply / report / session - the reply text of the turn (for SAM, after the
                             gateway resolved embeds and templates),
  file                     - the named CSV file in the arm's output files.
A table is any markdown table or CSV block whose header contains the key
column. The best-matching candidate is scored: a pass needs every truth row
present with every value correct (numbers within 0.005) and no extra rows.
Row order is reported but not required.
"""

import csv
import io
import re

import pathlib

import pandas as pd

REPO = pathlib.Path(__file__).resolve().parents[1]


def truth_file(path: str) -> pathlib.Path:
    """A task's truth file: task files store it relative to the repository root."""
    return REPO / path

# One cent, plus float slack: the tasks ask for 2-decimal rounding, and a value
# that sits on a half cent rounds either way depending on the engine (pandas and
# SQLite give 18.90 where DuckDB gives 18.89 for the same mean), so a one-cent
# difference is a correct answer, not a wrong row.
NUM_TOL = 0.01 + 1e-9
_MD_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_FENCE = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.DOTALL)


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9_]", "", h.strip().strip("*`").lower().replace(" ", "_"))


def markdown_tables(text: str) -> list[list[list[str]]]:
    tables, current = [], []
    for line in text.splitlines():
        if line.strip().startswith("|") or (current and "|" in line):
            if _MD_SEP.match(line):
                continue
            current.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


def csv_blocks(text: str) -> list[list[list[str]]]:
    blocks = [m.group(1) for m in _FENCE.finditer(text)]
    if text.count(",") > 20 and "|" not in text[:2000]:
        blocks.append(text)
    out = []
    for b in blocks:
        rows = [r for r in csv.reader(io.StringIO(b.strip())) if r]
        if len(rows) > 1:
            out.append(rows)
    return out


def candidates(text: str, key: str) -> list[pd.DataFrame]:
    out = []
    for rows in markdown_tables(text) + csv_blocks(text):
        header = [_norm_header(h) for h in rows[0]]
        if key not in header:
            continue
        body = [r + [""] * (len(header) - len(r)) for r in rows[1:] if len(r) >= 2]
        out.append(pd.DataFrame([r[:len(header)] for r in body], columns=header))
    return out


def _num(v) -> float | None:
    try:
        return float(str(v).replace(",", "").replace("$", "").strip().strip("*"))
    except ValueError:
        return None


def score(candidate: pd.DataFrame, truth: pd.DataFrame, key: str) -> dict:
    truth_rows = {str(r[key]): r for r in truth.to_dict("records")}
    got = {}
    for r in candidate.to_dict("records"):
        k = str(r.get(key, "")).strip().strip("*`")
        if k:
            got.setdefault(k, r)
    value_cols = [c for c in truth.columns if c != key]
    correct = 0
    for k, t in truth_rows.items():
        g = got.get(k)
        if g is None:
            continue
        ok = all(c in g and _num(g[c]) is not None and abs(_num(g[c]) - float(t[c])) <= NUM_TOL
                 for c in value_cols)
        correct += ok
    present = sum(1 for k in truth_rows if k in got)
    extra = sum(1 for k in got if k not in truth_rows)
    order = [str(r.get(key, "")).strip().strip("*`") for r in candidate.to_dict("records")]
    return {"rowsExpected": len(truth_rows), "rowsPresent": present, "rowsCorrect": correct, "extraRows": extra,
            "orderOk": [k for k in order if k in truth_rows] == list(truth_rows),
            "pass": correct == len(truth_rows) and extra == 0}


def grade_table(text: str, truth_path: str, key: str) -> dict:
    truth = pd.read_csv(truth_file(truth_path))
    best = {"rowsExpected": len(truth), "rowsPresent": 0, "rowsCorrect": 0, "extraRows": 0,
            "orderOk": False, "pass": False, "tablesFound": 0}
    cands = candidates(text or "", key)
    for c in cands:
        s = score(c, truth, key)
        if (s["pass"], s["rowsCorrect"], -s["extraRows"]) > (best["pass"], best["rowsCorrect"], -best["extraRows"]):
            best = s
    best["tablesFound"] = len(cands)
    return best


def names_top_row(text: str, truth_path: str, key: str) -> bool:
    """The reply names the first truth row's key and its revenue, within a cent."""
    top = pd.read_csv(truth_file(truth_path)).iloc[0]
    flat = (text or "").replace(",", "")
    if str(top[key]) not in flat:
        return False
    return any(abs(float(n) - float(top["revenue"])) <= NUM_TOL for n in re.findall(r"\d+\.\d+|\d+", flat))


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    key = spec["key"]
    per_turn = []
    if spec["mode"] in ("file", "filesession"):
        for i, (wanted, truth_path) in enumerate(zip(spec["expectedFiles"], spec["truth"])):
            content = next((v for p, v in files.items() if p.rsplit("/", 1)[-1] == wanted), "")
            result = {**grade_table(content, truth_path, key), "fileFound": bool(content)}
            if spec.get("notes"):
                result["noteOk"] = names_top_row(turns[i]["text"] if i < len(turns) else "", truth_path, key)
                result["pass"] = result["pass"] and result["noteOk"]
            per_turn.append(result)
    else:
        for i, truth_path in enumerate(spec["truth"]):
            text = turns[i]["text"] if i < len(turns) else ""
            per_turn.append(grade_table(text, truth_path, key))
    return {"pass": all(t["pass"] for t in per_turn) and len(per_turn) == len(spec["truth"]),
            "turnsPassed": sum(t["pass"] for t in per_turn), "turns": per_turn,
            "rowF1": round(sum(t["rowsCorrect"] for t in per_turn)
                           / max(1, sum(t["rowsExpected"] for t in per_turn)), 4)}
