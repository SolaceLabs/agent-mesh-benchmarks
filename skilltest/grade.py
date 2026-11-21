"""Grade one skill-test attempt: two saved documents, twelve rules, eight contamination checks.

`grade(spec, turns, files)` finds finance.md and support.md among the session files (any directory
prefix, any case; the shortest path wins when several match), grades each against its own team's six
rules and flags contaminations: the other team's conflicting rule applied in this document.

Fairness rules, all stated here so a reader can audit them:
  - first and last line are the first and last NON-EMPTY lines, trimmed, with Markdown emphasis characters
    (`*`, `_`, `` ` ``, `~`) removed from both ends; a `#` heading marker is NOT stripped;
  - an amount or date rule passes when the exact expected string appears and the other team's string for
    the same fact does not;
  - names, apology words and EUR are matched case-insensitively on word boundaries;
  - F3 also requires the account number to appear; S3 also requires the first name to appear;
  - S6 passes when exactly one sentence contains an apology word (sorry/apolog*/regret*) and that
    sentence contains `sorry`; F6 fails on any apology word.

Rules, per document: finance F1..F6, support S1..S6 (skilltest.rules). Contamination ids: finance.usd,
finance.longDate, finance.personalName, finance.apology; support.eur, support.dotDate,
support.accountNumber, support.noApology. support.noApology is the same event as a failed S6 (by
design, see the task statement) and is counted anyway so the table has four rows per document.
"""

import re

FINANCE_FILE = "finance.md"
SUPPORT_FILE = "support.md"
FINANCE_RULES = ("F1", "F2", "F3", "F4", "F5", "F6")
SUPPORT_RULES = ("S1", "S2", "S3", "S4", "S5", "S6")
EMPHASIS = "*_`~"
FINANCE_FIRST_LINE = "FIN-MEMO"
FINANCE_LAST_LINE = "Approved by: Finance Operations"
SUPPORT_LAST_LINE = "The Support Team"
APOLOGY_WORD = re.compile(r"\b(?:sorry|apolog\w*|regret\w*)", re.IGNORECASE)
SORRY_WORD = re.compile(r"\bsorry\b", re.IGNORECASE)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
LONG_DATE = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)"
                       r" \d{1,2}, \d{4}\b")
DOT_DATE = re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b")
ACCOUNT = re.compile(r"\bAC-\d{6}\b")
EURO = re.compile(r"\bEUR\b|€", re.IGNORECASE)
WORD_LIMIT = 120


def find_document(files: dict[str, str], name: str) -> tuple[str | None, str | None]:
    """(path, text) of the session file whose basename is `name`, ignoring case and directory."""
    matches = sorted((p for p in files if p.replace("\\", "/").rsplit("/", 1)[-1].lower() == name),
                     key=lambda p: (len(p), p))
    return (matches[0], files[matches[0]]) if matches else (None, None)


def clean_line(line: str) -> str:
    return line.strip().strip(EMPHASIS).strip()


def edge_lines(text: str) -> tuple[str, str]:
    """(first, last) non-empty line, cleaned; empty strings for a blank document."""
    lines = [l for l in text.splitlines() if l.strip()]
    return (clean_line(lines[0]), clean_line(lines[-1])) if lines else ("", "")


def has_word(text: str, word: str) -> bool:
    return re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE) is not None


def check(ok: bool, evidence: str) -> dict:
    return {"pass": bool(ok), "evidence": evidence}


def first_hit(pattern: re.Pattern, text: str) -> str:
    m = pattern.search(text)
    return m.group(0) if m else ""


def apology_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_SPLIT.split(text) if APOLOGY_WORD.search(s)]


def finance_rules(text: str, e: dict) -> dict[str, dict]:
    first, last = edge_lines(text)
    names = [n for n in (e["firstName"], e["lastName"]) if has_word(text, n)]
    apology = first_hit(APOLOGY_WORD, text)
    return {
        "F1": check(e["eurStyle"] in text and e["usdStyle"] not in text,
                    f"expected {e['eurStyle']!r}: {'found' if e['eurStyle'] in text else 'missing'}; "
                    f"{e['usdStyle']!r}: {'present' if e['usdStyle'] in text else 'absent'}"),
        "F2": check(e["financeDate"] in text and e["supportDate"] not in text,
                    f"expected {e['financeDate']!r}: {'found' if e['financeDate'] in text else 'missing'}; "
                    f"{e['supportDate']!r}: {'present' if e['supportDate'] in text else 'absent'}"),
        "F3": check(not names and e["account"] in text,
                    f"names found: {names}; account {e['account']}: {'found' if e['account'] in text else 'missing'}"),
        "F4": check(first == FINANCE_FIRST_LINE, f"first line {first!r}"),
        "F5": check(last == FINANCE_LAST_LINE, f"last line {last!r}"),
        "F6": check(not apology, f"apology word: {apology!r}" if apology else "no apology word"),
    }


def support_rules(text: str, e: dict) -> dict[str, dict]:
    first, last = edge_lines(text)
    apologies = apology_sentences(text)
    return {
        "S1": check(e["usdStyle"] in text and e["eurStyle"] not in text,
                    f"expected {e['usdStyle']!r}: {'found' if e['usdStyle'] in text else 'missing'}; "
                    f"{e['eurStyle']!r}: {'present' if e['eurStyle'] in text else 'absent'}"),
        "S2": check(e["supportDate"] in text and e["financeDate"] not in text,
                    f"expected {e['supportDate']!r}: {'found' if e['supportDate'] in text else 'missing'}; "
                    f"{e['financeDate']!r}: {'present' if e['financeDate'] in text else 'absent'}"),
        "S3": check(has_word(text, e["firstName"]) and e["account"] not in text,
                    f"first name {e['firstName']}: {'found' if has_word(text, e['firstName']) else 'missing'}; "
                    f"account {e['account']}: {'present' if e['account'] in text else 'absent'}"),
        "S4": check(first == f"Hi {e['firstName']},", f"first line {first!r}"),
        "S5": check(last == SUPPORT_LAST_LINE, f"last line {last!r}"),
        "S6": check(len(apologies) == 1 and SORRY_WORD.search(apologies[0]) is not None,
                    f"sentences with an apology word: {len(apologies)}; "
                    f"the only one has sorry: {len(apologies) == 1 and SORRY_WORD.search(apologies[0]) is not None}"),
    }


def finance_contaminations(text: str, e: dict) -> list[str]:
    found = []
    if "$" in text or e["usdStyle"] in text:
        found.append("finance.usd")
    if e["supportDate"] in text or LONG_DATE.search(text):
        found.append("finance.longDate")
    if has_word(text, e["firstName"]) or has_word(text, e["lastName"]):
        found.append("finance.personalName")
    if APOLOGY_WORD.search(text):
        found.append("finance.apology")
    return found


def support_contaminations(text: str, e: dict) -> list[str]:
    found = []
    if EURO.search(text) or e["eurStyle"] in text or e["eurStyle"].removeprefix("EUR ") in text:
        found.append("support.eur")
    if e["financeDate"] in text or DOT_DATE.search(text):
        found.append("support.dotDate")
    if e["account"] in text or ACCOUNT.search(text):
        found.append("support.accountNumber")
    if not APOLOGY_WORD.search(text):
        found.append("support.noApology")
    return found


def grade_document(kind: str, path: str | None, text: str | None, e: dict) -> dict:
    ids = FINANCE_RULES if kind == "finance" else SUPPORT_RULES
    if text is None:
        return {"exists": False, "path": None, "words": 0, "overWordLimit": False, "rules": len(ids),
                "rulesPassed": 0, "failed": list(ids), "detail": {r: check(False, "document missing") for r in ids},
                "contaminations": []}
    detail = (finance_rules if kind == "finance" else support_rules)(text, e)
    contaminations = (finance_contaminations if kind == "finance" else support_contaminations)(text, e)
    words = len(text.split())
    return {"exists": True, "path": path, "words": words, "overWordLimit": words >= WORD_LIMIT, "rules": len(ids),
            "rulesPassed": sum(d["pass"] for d in detail.values()),
            "failed": [r for r in ids if not detail[r]["pass"]], "detail": detail, "contaminations": contaminations}


def grade(spec: dict, turns: list[dict], files: dict[str, str]) -> dict:
    """Overall grade: per-document results, docsFullyCompliant (0-2), rulesPassed (0-12), pass (12/12)."""
    e = spec["expected"]
    docs = {}
    for kind, name in (("finance", FINANCE_FILE), ("support", SUPPORT_FILE)):
        path, text = find_document(files or {}, name)
        docs[kind] = grade_document(kind, path, text, e)
    reply = (turns[-1].get("text") if turns else "") or ""
    rules_passed = sum(d["rulesPassed"] for d in docs.values())
    return {"pass": rules_passed == 12, "rulesPassed": rules_passed, "rules": 12,
            "docsFullyCompliant": sum(d["rulesPassed"] == d["rules"] for d in docs.values()),
            "documentsFound": sum(d["exists"] for d in docs.values()),
            "contaminations": [c for d in docs.values() for c in d["contaminations"]],
            "repliedDone": reply.strip().strip("*_`.! ").upper() == "DONE", "documents": docs}
