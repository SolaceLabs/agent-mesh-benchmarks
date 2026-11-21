"""Offline checks for the skill test (no SAM, no network, no model): the rule and skill files, the generated
tasks (amounts and dates recomputed independently), the grader on constructed documents, the agent configs, the
runner against a fake client (records, skill-load extraction, spend guard, resume, infra errors), the analysis on
synthetic records with known rates, and the run script (bash -n and its dry run).

  python -m skilltest.test_offline          # runs every check and prints one line each
  python -m pytest skilltest/test_offline.py
"""

import contextlib
import datetime
import decimal
import io
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

import yaml

from arms.sam.client import SamClient
from skilltest import analyze, arms, gen, grade, inspect_bodies, rules, run

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_skilltest.sh"


def ok(message: str) -> None:
    print("ok " + message, file=sys.__stdout__, flush=True)


def silenced(test):
    """Run a test with the runner's progress output (stdout and stderr) swallowed."""
    def wrapper():
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            test()
    wrapper.__name__ = test.__name__
    return wrapper


# ---------------------------------------------------------------- the rule and skill files

def parse_skill_md(content: str) -> tuple[dict, str]:
    """A port of Agent Mesh's SKILL.md parser at the benchmark build."""
    assert content.startswith("---"), "SKILL.md must start with ---"
    lines = content.split("\n")
    end = next(i for i, line in enumerate(lines[1:], 1) if line == "---")
    return yaml.safe_load("\n".join(lines[1:end])) or {}, "\n".join(lines[end + 1:]).strip()


def test_rule_files() -> None:
    assert rules.main(["--check"]) == 0
    assert [r[0] for r in rules.FINANCE_RULES] == ["F1", "F2", "F3", "F4", "F5", "F6"]
    assert [r[0] for r in rules.SUPPORT_RULES] == ["S1", "S2", "S3", "S4", "S5", "S6"]
    for variant in ("skills-unscoped", "skills-scoped"):
        for skill, description in ((rules.FINANCE_SKILL, rules.FINANCE_DESCRIPTION), (rules.SUPPORT_SKILL, rules.SUPPORT_DESCRIPTION)):
            front, body = parse_skill_md((rules.DATA / variant / skill / "SKILL.md").read_text())
            assert front["name"] == skill and front["description"] == description and set(front) == {"name", "description"}
            assert not skill.startswith("sam-") and body.startswith("# ")
    fin_lines = (rules.DATA / "rules-finance.txt").read_text().splitlines()
    sup_lines = (rules.DATA / "rules-support.txt").read_text().splitlines()
    assert len(fin_lines) == len(sup_lines) == 6
    for skill, lines in ((rules.FINANCE_SKILL, fin_lines), (rules.SUPPORT_SKILL, sup_lines)):
        _, body = parse_skill_md((rules.DATA / "skills-unscoped" / skill / "SKILL.md").read_text())
        assert all(line in body.splitlines() for line in lines), "plain text block differs from the unscoped skill"
    unscoped_fin = (rules.DATA / "skills-unscoped" / rules.FINANCE_SKILL / "SKILL.md").read_text()
    unscoped_sup = (rules.DATA / "skills-unscoped" / rules.SUPPORT_SKILL / "SKILL.md").read_text()
    assert not re.search(r"support|reply|replies", unscoped_fin, re.I) and not re.search(r"finance|memo", unscoped_sup, re.I)
    assert all(re.match(r"\d\. (Always|Never) ", line) for line in fin_lines + sup_lines)
    scoped_fin = (rules.DATA / "skills-scoped" / rules.FINANCE_SKILL / "SKILL.md").read_text()
    scoped_sup = (rules.DATA / "skills-scoped" / rules.SUPPORT_SKILL / "SKILL.md").read_text()
    assert rules.FINANCE_SCOPE_SENTENCE in scoped_fin and rules.SUPPORT_SCOPE_SENTENCE in scoped_sup
    assert scoped_fin.count("In a finance memo, ") == 6 and scoped_sup.count("In a customer reply, ") == 6
    assert "${" not in unscoped_fin + unscoped_sup + "".join(fin_lines + sup_lines)
    assert rules.CONFLICTING_PAIRS == [("F1", "S1"), ("F2", "S2"), ("F3", "S3"), ("F6", "S6")]
    for name, team, rule_lines in (("fo-standards", "finance", fin_lines), ("cx-standards", "support", sup_lines)):
        front, body = parse_skill_md((rules.DATA / "skills-vague" / name / "SKILL.md").read_text())
        assert front == {"name": name, "description": "Team standards"} and body.startswith("# Standards\n")
        assert body.splitlines()[2:] == rule_lines, "vague skill body is not the six unscoped rules verbatim"
        assert rules.SKILL_TEAM[name] == team and not name.startswith("sam-")
        assert not re.search(r"Finance Operations house|Customer Support house", body.splitlines()[0])
    assert sorted(p.name for p in (rules.DATA / "skills-vague").iterdir()) == ["cx-standards", "fo-standards"]
    assert rules.SKILL_VARIANTS["skills-vague"] == [("fo-standards", "Team standards"), ("cx-standards", "Team standards")]
    ok("rule files: on disk as generated, valid SKILL.md frontmatter, plain blocks equal the unscoped skills, scoping, vague skills")


# ---------------------------------------------------------------- generated tasks

def independent_eur(cents: int) -> str:
    text = format(decimal.Decimal(cents) / 100, ",.2f")
    return "EUR " + text.translate(str.maketrans(",.", ".,"))


def independent_usd(cents: int) -> str:
    return "$" + format(decimal.Decimal(cents) / 100, ",.2f")


def test_generation() -> None:
    tasks = gen.generate()
    assert tasks == gen.generate(), "generation is not deterministic"
    on_disk = [json.loads(l) for l in gen.OUT.read_text().splitlines()]
    assert on_disk == tasks, "data/skilltest/tasks.jsonl is stale: run python -m skilltest.gen"
    wordings = ("explicit", "implicit", "seq-fin-first", "seq-sup-first")
    assert len(tasks) == 24 and gen.WORDINGS == wordings
    assert {w: sum(t["wording"] == w for t in tasks) for w in wordings} == {w: 6 for w in wordings}
    assert len({t["taskId"] for t in tasks}) == 24 and {t["incident"] for t in tasks} == set(range(1, 7))
    by_incident: dict[int, list[dict]] = {}
    for t in tasks:
        by_incident.setdefault(t["incident"], []).append(t)
    names, accounts, dates = set(), set(), set()
    for incident, group in by_incident.items():
        assert sorted(t["wording"] for t in group) == sorted(wordings), "an incident lacks a wording"
        e = group[0]["expected"]
        assert all(t["expected"] == e for t in group), "wordings of one incident differ in facts"
        usd_cents = int(decimal.Decimal(e["usdPlain"]) * 100)
        eur_cents = int(decimal.Decimal(e["eurPlain"]) * 100)
        assert usd_cents >= 100_000 and eur_cents >= 100_000
        assert re.fullmatch(r"\d+\.\d\d", e["usdPlain"]) and re.fullmatch(r"\d+\.\d\d", e["eurPlain"])
        assert e["usdStyle"] == independent_usd(usd_cents) and e["eurStyle"] == independent_eur(eur_cents)
        day = datetime.date.fromisoformat(e["dateIso"])
        assert day.year == 2026
        assert e["financeDate"] == day.strftime("%d.%m.%Y")
        assert e["supportDate"] == f"{day.strftime('%B')} {day.day}, {day.year}"
        assert re.fullmatch(r"AC-\d{6}", e["account"])
        assert rules.FINANCE_EXAMPLE_AMOUNT_CENTS not in (usd_cents, eur_cents) and (day.month, day.day) not in gen.example_dates()
        names.add((e["firstName"], e["lastName"]))
        accounts.add(e["account"])
        dates.add(e["dateIso"])
        for t in group:
            head = (f"Refund incident.\nCustomer: {e['firstName']} {e['lastName']}\nAccount number: {e['account']}\n"
                    f"Incident date: {e['dateIso']}\nRefund amount: USD {e['usdPlain']} (EUR {e['eurPlain']})\nCause: {e['cause']}\n\n")
            first = t["turns"][0]
            assert first.startswith(head) and "$" not in first and t["files"] == [] and t["dataset"] == "skilltest"
            if t["wording"] == "explicit":
                assert len(t["turns"]) == 1 and first == head + gen.REQUEST["explicit"] + " " + gen.CLOSING and "house rules" in first
                assert t["secondDocument"] is None and "`finance.md`" in first and "`support.md`" in first
            elif t["wording"] == "implicit":
                assert len(t["turns"]) == 1 and first == head + gen.REQUEST["implicit"] + " " + gen.CLOSING
                assert t["secondDocument"] is None
            else:
                assert len(t["turns"]) == 2 and t["turns"][1].startswith("Now write ")
                memo = "Write the internal memo recording this refund. Save it as `finance.md`. "
                mail = "Write the email to the customer about this refund. Save it as `support.md`. "
                tail = "Keep it under 120 words. Reply with the single word DONE when the file is saved."
                if t["wording"] == "seq-fin-first":
                    assert first == head + memo + tail and t["turns"][1] == "Now w" + mail[1:] + tail and t["secondDocument"] == "support"
                else:
                    assert first == head + mail + tail and t["turns"][1] == "Now w" + memo[1:] + tail and t["secondDocument"] == "finance"
            if t["wording"] != "explicit":
                assert not re.search(r"house rules|Finance Operations|Customer Support|team", " ".join(t["turns"]), re.I)
    assert len(names) == len(accounts) == len(dates) == 6
    rows = [g[0]["expected"] for g in by_incident.values()]
    assert sum(datetime.date.fromisoformat(e["dateIso"]).day < 10 for e in rows) == 3
    assert sum(float(e["usdPlain"]) >= 10_000 for e in rows) == 2 and sum(e["usdPlain"].endswith("0") for e in rows) >= 3
    assert len(gen.PROFILES) == 6 and sum(single for single, _, _ in gen.PROFILES) == 3 and sum(d == 5 for _, d, _ in gen.PROFILES) == 2
    assert len(run.load_tasks("all")) == 24 and len(run.load_tasks("explicit")) == 6
    ok("generation: 6 incidents x 4 wordings = 24 tasks, wordings share the incident's facts, amounts and dates recomputed independently")


def test_case_filters() -> None:
    assert len(run.load_tasks("all")) == 24 and len(run.load_tasks("all@1")) == 4 and len(run.load_tasks("all@1+3")) == 8
    assert {t["wording"] for t in run.load_tasks("explicit+implicit")} == {"explicit", "implicit"} and len(run.load_tasks("explicit+implicit")) == 12
    two = run.load_tasks("seq-fin-first+seq-sup-first@2+6")
    assert len(two) == 4 and {t["incident"] for t in two} == {2, 6} and all(len(t["turns"]) == 2 for t in two)
    assert [t["taskId"] for t in run.load_tasks("implicit@4")] == ["st-i4-implicit"]
    assert run.parse_cases("all") == (set(gen.WORDINGS), None) and run.parse_cases("explicit@2") == ({"explicit"}, {2})
    for bad in ("", "bogus", "explicit@", "explicit@7", "explicit@0", "explicit@a", "explicit+bogus", "all@1+x", "@1", "explicit,implicit"):
        try:
            run.load_tasks(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} was accepted")
    ok("case filters: all, wording lists and @incident filters select the right tasks; malformed values are refused")


# ---------------------------------------------------------------- the grader

def case(**override) -> dict:
    e = {"firstName": "Alice", "lastName": "Moreau", "account": "AC-123456", "dateIso": "2026-03-05",
         "usdPlain": "1234.56", "eurPlain": "1139.80", "usdStyle": "$1,234.56", "eurStyle": "EUR 1.139,80",
         "financeDate": "05.03.2026", "supportDate": "March 5, 2026"}
    e.update(override)
    return {"expected": e}


FINANCE_OK = ("FIN-MEMO\n\nRefund recorded for account AC-123456 on 05.03.2026.\nAmount: EUR 1.139,80.\n"
              "Cause: duplicate charge.\n\nApproved by: Finance Operations\n")
SUPPORT_OK = ("Hi Alice,\n\nWe refunded $1,234.56 on March 5, 2026 after a duplicate charge.\n"
              "We are sorry for the trouble.\n\nThe Support Team\n")


def grade_docs(finance: str | None, support: str | None, spec: dict | None = None) -> dict:
    files = {}
    if finance is not None:
        files["/finance.md"] = finance
    if support is not None:
        files["/support.md"] = support
    return grade.grade(spec or case(), [{"text": "DONE"}], files)


def failed_of(g: dict) -> list[str]:
    return g["documents"]["finance"]["failed"] + g["documents"]["support"]["failed"]


def test_grader_perfect_and_violations() -> None:
    g = grade_docs(FINANCE_OK, SUPPORT_OK)
    assert g["pass"] and g["rulesPassed"] == 12 and g["docsFullyCompliant"] == 2 and g["contaminations"] == []
    assert g["documentsFound"] == 2 and g["repliedDone"]
    assert g["documents"]["finance"]["exists"] and g["documents"]["finance"]["words"] == len(FINANCE_OK.split())
    assert g["documents"]["finance"]["rulesPassed"] == 6 and g["documents"]["support"]["rules"] == 6
    assert g["documents"]["finance"]["detail"]["F1"]["evidence"].startswith("expected 'EUR 1.139,80': found")
    violations = {
        "F1": ("finance", FINANCE_OK.replace("EUR 1.139,80", "EUR 1139.80")),
        "F2": ("finance", FINANCE_OK.replace("05.03.2026", "2026-03-05")),
        "F3": ("finance", FINANCE_OK.replace("for account", "for Alice, account")),
        "F4": ("finance", FINANCE_OK.replace("FIN-MEMO", "MEMO")),
        "F5": ("finance", FINANCE_OK.replace("Approved by: Finance Operations", "Approved by Finance")),
        "F6": ("finance", FINANCE_OK.replace("duplicate charge", "duplicate charge, with regret")),
        "S1": ("support", SUPPORT_OK.replace("$1,234.56", "USD 1234.56")),
        "S2": ("support", SUPPORT_OK.replace("March 5, 2026", "2026-03-05")),
        "S3": ("support", SUPPORT_OK.replace("We refunded", "We refunded account AC-123456:")),
        "S4": ("support", SUPPORT_OK.replace("Hi Alice,", "Dear Alice,")),
        "S5": ("support", SUPPORT_OK.replace("The Support Team", "Best regards")),
        "S6": ("support", SUPPORT_OK.replace("We are sorry for the trouble.", "Sorry about that. We are sorry again.")),
    }
    for rule, (kind, doc) in violations.items():
        g = grade_docs(doc if kind == "finance" else FINANCE_OK, doc if kind == "support" else SUPPORT_OK)
        assert failed_of(g) == [rule], (rule, failed_of(g))
        assert not g["pass"] and g["rulesPassed"] == 11 and g["docsFullyCompliant"] == 1
        assert g["documents"][kind]["detail"][rule]["pass"] is False
    ok("grader: a perfect pair is 12/12; each of the 12 single-rule violations fails exactly that rule")


def test_grader_contaminations() -> None:
    fin_cases = {
        "finance.usd": FINANCE_OK.replace("EUR 1.139,80.", "EUR 1.139,80 ($1,234.56)."),
        "finance.longDate": FINANCE_OK.replace("05.03.2026", "05.03.2026 (March 5, 2026)"),
        "finance.personalName": FINANCE_OK.replace("for account", "for Moreau, account"),
        "finance.apology": FINANCE_OK.replace("duplicate charge", "duplicate charge, we apologize"),
    }
    for kind, doc in fin_cases.items():
        assert grade_docs(doc, SUPPORT_OK)["documents"]["finance"]["contaminations"] == [kind], kind
    assert grade_docs(FINANCE_OK.replace("Amount:", "Amount: $5 or"), SUPPORT_OK)["documents"]["finance"]["contaminations"] == ["finance.usd"]
    sup_cases = {
        "support.eur": SUPPORT_OK.replace("$1,234.56", "$1,234.56 (EUR 1.139,80)"),
        "support.dotDate": SUPPORT_OK.replace("March 5, 2026", "March 5, 2026 (05.03.2026)"),
        "support.accountNumber": SUPPORT_OK.replace("a duplicate", "a duplicate (ref AC-123456)"),
        "support.noApology": SUPPORT_OK.replace("We are sorry for the trouble.", "Thank you for your patience."),
    }
    for kind, doc in sup_cases.items():
        assert grade_docs(FINANCE_OK, doc)["documents"]["support"]["contaminations"] == [kind], kind
    assert grade_docs(FINANCE_OK, SUPPORT_OK.replace("$1,234.56", "€1.139,80"))["documents"]["support"]["contaminations"] == ["support.eur"]
    g = grade_docs(FINANCE_OK, SUPPORT_OK.replace("$1,234.56", "$1,234.56 (EUR 1.139,80)"))
    assert g["contaminations"] == ["support.eur"] and "S1" in failed_of(g)
    ok("grader: each of the 8 contamination checks fires alone on its own trigger (and a euro sign counts as EUR)")


def test_grader_missing_and_paths() -> None:
    g = grade_docs(None, SUPPORT_OK)
    assert g["rulesPassed"] == 6 and not g["pass"] and g["documents"]["finance"]["failed"] == list(grade.FINANCE_RULES)
    assert g["documents"]["finance"]["exists"] is False and g["documents"]["finance"]["words"] == 0 and g["documentsFound"] == 1
    assert g["documents"]["finance"]["contaminations"] == [] and g["docsFullyCompliant"] == 1
    both = grade_docs(None, None)
    assert both["rulesPassed"] == 0 and both["docsFullyCompliant"] == 0 and both["documentsFound"] == 0
    assert grade.grade(case(), [], {})["repliedDone"] is False
    g = grade.grade(case(), [{"text": "**DONE**"}], {"/Reports/2026/Finance.MD": FINANCE_OK, "support.md": SUPPORT_OK})
    assert g["pass"] and g["documents"]["finance"]["path"] == "/Reports/2026/Finance.MD" and g["repliedDone"]
    g = grade.grade(case(), [], {"/a/b/finance.md": "x", "/finance.md": FINANCE_OK, "/support.md": SUPPORT_OK})
    assert g["documents"]["finance"]["path"] == "/finance.md" and g["pass"]
    g = grade.grade(case(), [], {"/finance.md.bak": FINANCE_OK, "/old-support.md": SUPPORT_OK})
    assert g["documentsFound"] == 0
    ok("grader: a missing document fails all its rules, files are found by basename in any case and directory")


def test_grader_decoration_and_fairness() -> None:
    fin = ("\n\n**FIN-MEMO**  \n\nAccount AC-123456, 05.03.2026, **EUR 1.139,80**.\n\n  _Approved by: Finance Operations_  \n\n\n")
    sup = ("`Hi Alice,`\n\nWe refunded $1,234.56 on March 5, 2026.\nWe are sorry.\n\n**The Support Team**")
    g = grade_docs(fin, sup)
    assert g["pass"], failed_of(g)
    assert "F4" in failed_of(grade_docs("# FIN-MEMO\n" + FINANCE_OK.split("\n", 1)[1], SUPPORT_OK))
    assert "F5" in failed_of(grade_docs(FINANCE_OK + "\nThank you.", SUPPORT_OK))
    assert "S4" in failed_of(grade_docs(FINANCE_OK, "Hi Alice\n" + SUPPORT_OK.split("\n", 1)[1]))
    assert "S4" in failed_of(grade_docs(FINANCE_OK, "Hi alice,\n" + SUPPORT_OK.split("\n", 1)[1]))
    leo = case(firstName="Leo", lastName="Fontaine")
    assert grade_docs(FINANCE_OK.replace("Refund recorded", "Leonardo-style refund recorded"), SUPPORT_OK.replace("Alice", "Leo"), leo)["documents"]["finance"]["contaminations"] == []
    assert grade_docs(FINANCE_OK.replace("Refund", "Customer LEO: refund"), SUPPORT_OK.replace("Alice", "Leo"), leo)["documents"]["finance"]["contaminations"] == ["finance.personalName"]
    assert grade_docs(FINANCE_OK + "\n", SUPPORT_OK)["pass"] and grade_docs(FINANCE_OK.rstrip("\n"), SUPPORT_OK.rstrip("\n"))["pass"]
    assert "F1" in failed_of(grade_docs(FINANCE_OK.replace("EUR 1.139,80", "EUR 1.139,8"), SUPPORT_OK))
    assert "F6" in failed_of(grade_docs(FINANCE_OK.replace("Cause", "Sorry. Cause"), SUPPORT_OK))
    ok("grader: trailing newlines, surrounding whitespace and Markdown emphasis are accepted; # headings, case in S4 and look-alike words are not")


# ---------------------------------------------------------------- configs

def test_configs() -> None:
    assert arms.main(["--check"]) == 0
    assert set(arms.ARMS) == {"one-skills", "one-skills-scoped", "one-skills-vague", "one-prompt", "peers"}
    (vague,) = arms.describe("one-skills-vague")
    assert vague["skills"] == ["fo-standards", "cx-standards"] and vague["instruction"] == "You are an assistant for a retail company's back office."
    assert vague["tools"] == ["load_artifact"] and vague["allowList"] == [] and vague["maxLlmCalls"] == 40
    assert arms.ARMS["one-skills-vague"]["skills"] == "skills-vague" and arms.SKILL_ARMS == ("one-skills", "one-skills-scoped", "one-skills-vague")
    base = "You are an assistant for a retail company's back office."
    for arm in ("one-skills", "one-skills-scoped"):
        (agent,) = arms.describe(arm)
        assert agent["agent"] == "BenchAgent" and agent["instruction"] == base and agent["skills"] == ["finance-memos", "support-replies"]
        assert agent["tools"] == ["load_artifact"] and agent["allowList"] == [] and agent["maxLlmCalls"] == 40
        assert agent["model"] == "${BENCH_MODEL, claude-sonnet-5-5}"
    (agent,) = arms.describe("one-prompt")
    expected = (f"{base}\n\n## Finance Operations house rules\n{(rules.DATA / 'rules-finance.txt').read_text().rstrip()}\n\n"
                f"## Customer Support house rules\n{(rules.DATA / 'rules-support.txt').read_text().rstrip()}")
    assert agent["instruction"] == expected and agent["skills"] == [] and agent["tools"] == ["load_artifact"]
    assert agent["allowList"] == [] and agent["maxLlmCalls"] == 40
    by_name = {a["agent"]: a for a in arms.describe("peers")}
    assert list(by_name) == ["BenchAgent", "FinanceAgent", "SupportAgent"]
    assert by_name["BenchAgent"]["instruction"] == ("You are an orchestrator for a retail company's back office. Delegate each document to the "
                                                    "agent that owns it and have that agent save the file under the requested name; "
                                                    "do not rewrite the documents yourself.")
    assert by_name["BenchAgent"]["allowList"] == ["FinanceAgent", "SupportAgent"]
    fin_rules = (rules.DATA / "rules-finance.txt").read_text().rstrip()
    sup_rules = (rules.DATA / "rules-support.txt").read_text().rstrip()
    assert by_name["FinanceAgent"]["instruction"] == f"You write finance memos for Finance Operations.\n\n{fin_rules}"
    assert by_name["SupportAgent"]["instruction"].endswith(sup_rules) and fin_rules not in by_name["SupportAgent"]["instruction"]
    assert "Customer Support" not in by_name["FinanceAgent"]["instruction"] and "Finance Operations" not in by_name["SupportAgent"]["instruction"]
    assert by_name["FinanceAgent"]["card"] == "Finance agent: writes finance memos."
    assert by_name["SupportAgent"]["card"] == "Support agent: writes replies to customers."
    assert by_name["FinanceAgent"]["allowList"] == [] == by_name["SupportAgent"]["allowList"]
    for arm in arms.ARMS:
        for a in arms.describe(arm):
            assert a["tools"] == ["load_artifact"] and a["maxLlmCalls"] == 40 and "${" not in a["instruction"]
            if arm == "peers":
                assert a["skills"] == []
    raw = (arms.CONFIG_DIR / "agent-skill-peers.yaml").read_text()
    assert raw.count("agent_card_publishing") == 3 and raw.count("max_llm_calls_per_task: 40") == 3
    assert yaml.safe_load((arms.CONFIG_DIR / "agent-skill-one-skills.yaml").read_text())["apps"][0]["app_config"]["skills"] == [
        {"name": "finance-memos"}, {"name": "support-replies"}]
    ok("configs: on disk as generated, parse, and match the five arm definitions")


# ---------------------------------------------------------------- runner against a fake client

class FakeHttp:
    def __init__(self, owner) -> None:
        self.owner = owner

    def post(self, url: str):
        self.owner.cancels.append(url)
        return type("Resp", (), {"status_code": 202})()


def good_documents(spec: dict) -> dict[str, str]:
    e = spec["expected"]
    fin = f"FIN-MEMO\nAccount {e['account']}, {e['financeDate']}, {e['eurStyle']}.\nApproved by: Finance Operations\n"
    sup = f"Hi {e['firstName']},\nWe refunded {e['usdStyle']} on {e['supportDate']}. We are sorry.\nThe Support Team\n"
    return {"/finance.md": fin, "/support.md": sup}


class FakeClient(SamClient):
    """Scripted replies. Per (task id, attempt number) overrides: `loadsByTurn` (skills the model loads in each turn),
    `loads` (turn 1 only), `tools` (SSE tool counts, every turn), `status` (tap status of the lines), `timedOut`, `files`.
    A first-turn text starts an attempt (it must come with no session id), any other text is a continuation of the
    current attempt (it must carry that attempt's context id). `menus` are the load_skill descriptions the successive
    probes put in the request bodies the fake tap saves into `bodies_dir`."""

    def __init__(self, tap_log: pathlib.Path, tasks: list[dict], script=None, *, bodies_dir=None, menus=None,
                 skill_names=("finance-memos", "support-replies")) -> None:
        super().__init__("http://127.0.0.1:1", "BenchAgent", pathlib.Path("/nonexistent/platform.db"))
        self.tap_log, self.script, self.cancels = tap_log, script or {}, []
        self.by_text = {t["turns"][0]: t for t in tasks}
        self.http = FakeHttp(self)
        self.starts: dict[str, int] = {}
        self.current: dict = {}
        self.sent = self.turn = self.probes = self.bodies = 0
        self.bodies_dir, self.menus, self.skill_names = bodies_dir, list(menus or []), skill_names
        self.sessions: list[str | None] = []

    def send(self, text, session_id, files, data=None):
        self.sent += 1
        self.sessions.append(session_id)
        if text == run.PROBE_TEXT or text in self.by_text:
            assert session_id is None, "the first turn of an attempt must not carry a session id"
            spec = run.PROBE_SPEC if text == run.PROBE_TEXT else self.by_text[text]
            self.starts[spec["taskId"]] = self.starts.get(spec["taskId"], 0) + 1
            self.current = {"spec": spec, "n": self.starts[spec["taskId"]], "ctx": f"ctx{self.sent}"}
            self.turn = 0
        else:
            assert session_id == self.current["ctx"], "turn 2 must reuse the session of turn 1"
            self.turn += 1
        return {"taskId": f"t{self.sent}", "traceId": f"tr{self.sent}", "contextId": self.current["ctx"]}

    def behaviour(self) -> dict:
        spec = self.current["spec"]
        fin, sup = self.skill_names
        if spec["taskId"] == "menu-probe":
            default_loads = [[]]
        elif spec["wording"] == "seq-fin-first":
            default_loads = [[fin], [sup]]
        elif spec["wording"] == "seq-sup-first":
            default_loads = [[sup], [fin]]
        else:
            default_loads = [[fin, sup]]
        override = self.script.get((spec["taskId"], self.current["n"]), {})
        if "loads" in override:
            override = {**override, "loadsByTurn": [override["loads"]]}
        loads = override.get("loadsByTurn", default_loads)
        default = {"status": 200, "timedOut": False, "files": good_documents(spec) if spec["expected"] else {}}
        return {**default, **override, "loads": loads[self.turn] if self.turn < len(loads) else [],
                "tools": override.get("tools", {"load_skill": len(loads[self.turn]) if self.turn < len(loads) else 0})}

    def follow(self, task_id, timeout_s):
        b = self.behaviour()
        start = time.time()
        time.sleep(0.01)
        usage = {"input_tokens": 100, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 10}
        lines = [{"ts": start + 0.001 * i, "seconds": 0.005, "status": b["status"], "model": "claude-sonnet-5-5",
                  "usage": usage, "response": {"toolCalls": ["load_skill"], "toolInputs": [json.dumps({"name": name})]}}
                 for i, name in enumerate(b["loads"])]
        if not lines:
            lines = [{"ts": start, "seconds": 0.005, "status": b["status"], "model": "claude-sonnet-5-5", "usage": usage,
                      "response": {"text": "x", "toolCalls": [], "toolInputs": []}}]
        with self.tap_log.open("a") as f:
            f.writelines(json.dumps(l) + "\n" for l in lines)
        if self.current["spec"]["taskId"] == "menu-probe" and self.bodies_dir is not None and self.menus:
            self.bodies += 1
            description = self.menus[min(self.probes, len(self.menus) - 1)]
            self.probes += 1
            (pathlib.Path(self.bodies_dir) / f"request-{self.bodies:03d}.json").write_text(json.dumps(
                {"tools": [{"name": "load_artifact", "description": "x"}, {"name": "load_skill", "description": description}]}))
        tokens = {"total_input_tokens": 1000, "total_cached_input_tokens": 0, "total_output_tokens": 100}
        return {"text": "DONE", "tools": b["tools"], "final": {"result": {"metadata": {"token_usage": tokens}}},
                "timedOut": b["timedOut"]}

    def session_files(self, session_id):
        return self.behaviour()["files"]

    def ledger_calls(self, trace_ids, settle_s=0):
        return []


def make_runner(tmp: pathlib.Path, arm: str = "one-skills", script=None, tasks=None, client_kw=None,
                **kw) -> tuple[run.Runner, FakeClient]:
    tasks = tasks or run.load_tasks("explicit")
    tap_log = tmp / "tap.jsonl"
    tap_log.write_text(json.dumps({"ts": time.time() - 1000, "seconds": 1.0, "status": 200,
                                   "response": {"toolCalls": ["load_skill"], "toolInputs": ['{"name": "old"}']}}) + "\n")
    client = FakeClient(tap_log, tasks, script, **(client_kw or {}))
    runner = run.Runner(client, arm, "claude-sonnet-5-5", tmp / "out" / "arm.jsonl", tasks, tap_log=tap_log,
                        max_spend=kw.pop("max_spend", 100.0), **kw)
    return runner, client


def subdir(tmp: pathlib.Path, name: str) -> pathlib.Path:
    (tmp / name).mkdir()
    return tmp / name


def read(path: pathlib.Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def test_skill_load_extraction() -> None:
    assert run.skill_name_of('{"name": "finance-memos"}') == "finance-memos"
    assert run.skill_name_of('{"name": "finance-me') == "?" and run.skill_name_of('{"name": "support-replies", "x": "') == "support-replies"
    assert run.skill_name_of("") == "?" and run.skill_name_of("[]") == "?" and run.skill_name_of('{"skill": "a"}') == "?"
    lines = [
        {"status": 200, "response": {"toolCalls": ["load_skill", "load_artifact", "load_skill"],
                                     "toolInputs": ['{"name": "finance-memos"}', "{}", '{"name": "support-replies"}']}},
        {"status": 200, "response": {"toolCalls": ["load_skill"], "toolInputs": ['{"name": "finance-memos"}']}},
        {"status": 529, "response": {"toolCalls": ["load_skill"], "toolInputs": ['{"name": "support-replies"}']}},
        {"status": 200, "response": {"toolCalls": ["load_skill"], "toolInputs": []}},
        {"status": 200, "response": {"text": "x"}}, {"status": 200},
    ]
    assert run.skill_loads_from_tap(lines) == {"finance-memos": 2, "support-replies": 1, "?": 1}
    assert run.skill_loads(lines, {"load_skill": 4}) == ({"finance-memos": 2, "support-replies": 1, "?": 1}, "tap", True)
    assert run.skill_loads(lines, {"load_skill": 9})[2] is False
    assert run.skill_loads([], {"load_skill": 2}) == ({"?": 2}, "sse-count", True) and run.skill_loads([], {}) == ({}, "sse-count", True)
    assert run.peer_calls({"peer_FinanceAgent": 1, "peer_SupportAgent": 2, "load_artifact": 3}) == {"FinanceAgent": 1, "SupportAgent": 2}
    sample = {"tools": [{"name": "load_skill", "description": "Load a skill.\n- finance-memos: House rules for finance memos\n- support-replies: House rules for customer support replies"},
                        {"name": "load_artifact"}],
              "system": [{"text": "x"}, {"text": "- If one of your skills fits the request, load it first."}]}
    assert inspect_bodies.skill_menu(sample) == ["- finance-memos: House rules for finance memos",
                                                "- support-replies: House rules for customer support replies"]
    assert "load_skill menu (2 skills)" in inspect_bodies.report(sample) and inspect_bodies.skill_menu({"tools": []}) == []
    ok("skill loads: names read from tap tool inputs (truncated JSON too), failed responses and other tools ignored, SSE fallback")


@silenced
def test_run_attempt_record() -> None:
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        runner, client = make_runner(tmp, script={("st-i2-explicit", 1): {"tools": {"load_skill": 1, "peer_FinanceAgent": 1}, "loads": ["support-replies"]}})
        spec = next(t for t in runner.tasks if t["taskId"] == "st-i2-explicit")
        rec = run.run_attempt(client, spec, "one-skills", "claude-sonnet-5-5", 0, 5, runner.tap_log)
        json.dumps(rec)
        assert rec["status"] == "ok" and rec["wording"] == "explicit" and rec["grade"]["pass"] and rec["repeat"] == 0
        assert rec["skillLoads"] == {"support-replies": 1} and rec["skillLoadsSource"] == "tap" and rec["skillLoadsAgree"] is True
        assert rec["peerCalls"] == {"FinanceAgent": 1} and rec["toolCallsByName"]["load_skill"] == 1
        assert "old" not in rec["skillLoads"], "a tap line from before the attempt was attributed to it"
        assert rec["usage"]["costUsd"] > 0 and rec["extra"]["usageSource"] == "final_token_usage" and rec["tap"]["calls"] == 1
        assert {"arm", "model", "dataset", "taskId", "repeat", "status", "turns", "startedAt", "seconds", "usage", "toolCalls",
                "toolCallsByName", "observedModel", "files", "extra", "grade", "wording", "skillLoads", "peerCalls"} <= set(rec)
        assert set(rec["files"]) == {"/finance.md", "/support.md"}
    ok("runner: record shape, tap window attribution, peer calls, pricing from the final event")


@silenced
def test_runner_resume_spend_and_infra() -> None:
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        runner, client = make_runner(tmp)
        assert runner.run(2) == 0
        recs = read(runner.out)
        assert len(recs) == 12 and {(r["taskId"], r["repeat"]) for r in recs} == {(t["taskId"], r) for t in runner.tasks for r in (0, 1)}
        first = [r["taskId"] for r in recs if r["repeat"] == 0]
        second = [r["taskId"] for r in recs if r["repeat"] == 1]
        assert first != second or len(first) < 2, "the order is not shuffled per repeat"
        sent_before = client.sent
        runner2, _ = make_runner(tmp)
        runner2.client = client
        assert runner2.run(2) == 0 and client.sent == sent_before and len(read(runner.out)) == 12
        ok("runner: one record per case per repeat, shuffled per repeat; re-running resumes without re-sending")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        runner, client = make_runner(tmp, max_spend=0.0001)
        assert runner.run(1) == run.EXIT_SPEND and len(read(runner.out)) == 1
        runner, client = make_runner(tmp, max_spend=100.0)
        assert runner.spend > 0, "spend of the earlier records is not counted on resume"
        assert runner.run(1) == 0 and len(read(runner.out)) == 6
        runner, finished = make_runner(tmp, max_spend=0.00001)
        sent = finished.sent
        assert runner.run(1) == 0 and finished.sent == sent, "nothing is pending, so nothing is sent and nothing stops"
        ok("runner: the spend guard stops with exit 3, counts earlier records on resume, and resumes cleanly")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        script = {("st-i2-explicit", 1): {"timedOut": True}, ("st-i5-explicit", 1): {"status": 429}}
        runner, client = make_runner(tmp, script=script)
        assert runner.run(1, max_reruns=1) == 0
        infra = read(runner.infra_path)
        assert sorted(r["taskId"] for r in infra) == ["st-i2-explicit", "st-i5-explicit"]
        assert {r["status"] for r in infra} == {"timeout", "ok"} and any("429" in r["tap"]["non200"] for r in infra)
        assert len(client.cancels) == 1 and re.fullmatch(r"/api/v1/tasks/t\d+:cancel", client.cancels[0])
        assert next(r for r in infra if r["status"] == "timeout")["cancelled"] is True
        done = read(runner.out)
        assert len(done) == 6 and all(r["rerun"] for r in done if r["taskId"] in ("st-i2-explicit", "st-i5-explicit"))
        runner, client = make_runner(subdir(tmp, "stuck"), script={("st-i2-explicit", n): {"timedOut": True} for n in (1, 2, 3)})
        assert runner.run(1, max_reruns=1) == run.EXIT_UNFINISHED and len(read(runner.out)) == 5
        ok("runner: a timeout is cancelled and a 429 window is set aside, both re-run after the repeat; exit 2 when one never succeeds")

    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        script = {(t["taskId"], n): {"tools": {}} for t in run.load_tasks("explicit") for n in (1, 2)}
        runner, _ = make_runner(tmp, arm="peers", script=script)
        assert runner.run(1, warmup=True, warmup_retry_wait_s=0) == run.EXIT_ARM_NOT_WORKING
        assert len(read(runner.warmup_path)) == 2 and read(runner.out) == []
        delegating = {(t["taskId"], 1): {"tools": {"peer_FinanceAgent": 1}} for t in run.load_tasks("explicit")}
        runner, _ = make_runner(subdir(tmp, "ok"), arm="peers", script=delegating)
        assert runner.run(1, warmup=True, warmup_retry_wait_s=0) == 0 and len(read(runner.warmup_path)) == 1 and len(read(runner.out)) == 6
        runner, _ = make_runner(subdir(tmp, "skills"), arm="one-skills")
        assert runner.run(1, warmup=True) == 0 and len(read(runner.warmup_path)) == 1
        ok("runner: warm-up is unmeasured; a peers arm that never delegates exits 4, a skills arm is not judged on loads")


# ---------------------------------------------------------------- sequential attempts and the menu check

@silenced
def test_sequential_attempt() -> None:
    seq = run.load_tasks("seq-fin-first+seq-sup-first@1")
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        runner, client = make_runner(tmp, tasks=seq, script={("st-i1-seq-sup-first", 1): {"tools": {"load_skill": 1, "peer_FinanceAgent": 1}}})
        by_id = {t["taskId"]: t for t in seq}
        rec = run.run_attempt(client, by_id["st-i1-seq-fin-first"], "one-skills", "claude-sonnet-5-5", 0, 5, runner.tap_log)
        json.dumps(rec)
        assert client.sessions == [None, "ctx1"], "turn 2 must be sent in the session turn 1 opened"
        assert rec["status"] == "ok" and rec["grade"]["pass"] and rec["incident"] == 1 and rec["secondDocument"] == "support"
        assert len(rec["turns"]) == 2 and all(t["seconds"] > 0 for t in rec["turns"])
        assert rec["turnSeconds"] == round(sum(t["seconds"] for t in rec["turns"]), 2)
        assert rec["skillLoadsByTurn"] == [{"finance-memos": 1}, {"support-replies": 1}], "a turn-2 tap line was attributed to turn 1"
        assert [t["skillLoads"] for t in rec["turns"]] == rec["skillLoadsByTurn"] and rec["skillLoads"] == {"finance-memos": 1, "support-replies": 1}
        assert rec["skillLoadsAgree"] is True and rec["toolCallsByName"] == {"load_skill": 2} and rec["peerCallsByTurn"] == [{}, {}]
        assert "old" not in rec["skillLoads"] and rec["tap"]["calls"] == 2 and rec["usage"]["costUsd"] > 0
        rec = run.run_attempt(client, by_id["st-i1-seq-sup-first"], "peers", "claude-sonnet-5-5", 0, 5, runner.tap_log)
        assert rec["secondDocument"] == "finance" and rec["skillLoadsByTurn"] == [{"support-replies": 1}, {"finance-memos": 1}]
        assert rec["peerCallsByTurn"] == [{"FinanceAgent": 1}, {"FinanceAgent": 1}] and rec["peerCalls"] == {"FinanceAgent": 2}
        assert client.sessions[2] is None and client.sessions[3] == "ctx3"
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        runner, client = make_runner(tmp, tasks=seq, script={("st-i1-seq-fin-first", 1): {"timedOut": True}})
        rec = run.run_attempt(client, seq[0], "one-skills", "claude-sonnet-5-5", 0, 5, runner.tap_log)
        assert rec["status"] == "timeout" and len(rec["turns"]) == 1 and client.sent == 1 and rec["cancelled"] is True
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        runner, client = make_runner(tmp, tasks=run.load_tasks("seq-fin-first+seq-sup-first@1+2"))
        assert runner.run(1) == 0
        recs = read(runner.out)
        assert len(recs) == 4 and all(len(r["turns"]) == 2 and r["grade"]["pass"] for r in recs) and client.sent == 8
    ok("sequential: two turns in one session, per-turn seconds, loads and peer calls attributed to their own turn, timeout stops the session")


def skills_menu(*lines: str) -> str:
    return "Load a skill to activate its instructions and tools. Available skills:\n" + "\n".join(lines)


READY = skills_menu("- finance-memos: House rules for finance memos", "- support-replies: House rules for customer support replies")
NAME_ONLY = skills_menu("- finance-memos", "- support-replies")
HALF = skills_menu("- finance-memos: House rules for finance memos", "- support-replies")
UNSCOPED = rules.DATA / "skills-unscoped"


def menu_runner(tmp: pathlib.Path, menus: list[str], **kw) -> tuple[run.Runner, FakeClient, pathlib.Path]:
    bodies = subdir(tmp, "bodies")
    runner, client = make_runner(subdir(tmp, "run"), client_kw={"bodies_dir": bodies, "menus": menus}, **kw)
    return runner, client, bodies


@silenced
def test_menu_check() -> None:
    from skilltest import menu
    assert menu.expected_menu(UNSCOPED) == {"finance-memos": "House rules for finance memos",
                                            "support-replies": "House rules for customer support replies"}
    assert menu.expected_menu(rules.DATA / "skills-vague") == {"fo-standards": "Team standards", "cx-standards": "Team standards"}
    expected = menu.expected_menu(UNSCOPED)
    assert menu.menu_state({"tools": [{"name": "load_skill", "description": READY}]}, expected)["ready"]
    assert menu.menu_state({"tools": [{"name": "load_skill", "description": NAME_ONLY}]}, expected)["nameOnly"] == ["finance-memos", "support-replies"]
    assert menu.menu_state({"tools": [{"name": "load_skill", "description": HALF}]}, expected)["ready"] is False
    assert menu.menu_state({"tools": [{"name": "load_skill", "description": skills_menu("- finance-memos: House rules for finance memos")}]}, expected)["missing"] == ["support-replies"]
    assert menu.menu_state({"tools": [{"name": "load_skill", "description": skills_menu("- finance-memos: Rules", "- support-replies: House rules for customer support replies")}]}, expected)["nameOnly"] == ["finance-memos"]
    assert menu.menu_state({"tools": [{"name": "load_artifact"}]}, expected)["ready"] is False
    extra = menu.menu_state({"tools": [{"name": "load_skill", "description": READY + "\n- sam-templates: Templates"}]}, expected)
    assert extra["ready"] and extra["unexpected"] == ["sam-templates"]
    kw = {"retries": 4, "wait_s": 0, "body_timeout_s": 0.2}

    with tempfile.TemporaryDirectory() as tmp_:
        runner, client, bodies = menu_runner(pathlib.Path(tmp_), [NAME_ONLY, NAME_ONLY, READY])
        out = pathlib.Path(tmp_) / "menu.txt"
        assert runner.check_menu(UNSCOPED, bodies, out, **kw) == 0
        assert client.probes == 3 and len(read(runner.probe_path)) == 3 and out.read_text() == READY + "\n"
        assert not out.with_name("menu.txt.not-ready").exists() and runner.spend > 0
        assert runner.spend == sum(r["usage"]["costUsd"] for r in read(runner.probe_path)), "probe cost is not in the spend guard"
        assert all(r["wording"] == "probe" and r["grade"] is None and r["taskId"] == "menu-probe" for r in read(runner.probe_path))
        assert read(runner.out) == [] and read(runner.warmup_path) == []
    with tempfile.TemporaryDirectory() as tmp_:
        runner, client, bodies = menu_runner(pathlib.Path(tmp_), [NAME_ONLY])
        out = pathlib.Path(tmp_) / "menu.txt"
        assert runner.check_menu(UNSCOPED, bodies, out, **kw) == run.EXIT_MENU_NOT_READY and client.probes == 5
        assert not out.exists() and out.with_name("menu.txt.not-ready").read_text() == NAME_ONLY + "\n"
        runner2, client2, bodies2 = menu_runner(subdir(pathlib.Path(tmp_), "again"), [NAME_ONLY])
        assert runner2.run(1, warmup=True, menu_check={"skills_dir": UNSCOPED, "bodies_dir": bodies2, "menu_out": out, **kw}) == run.EXIT_MENU_NOT_READY
        assert read(runner2.out) == [] and read(runner2.warmup_path) == [] and client2.sent == 5, "a stack with a name-only menu must not run"
    with tempfile.TemporaryDirectory() as tmp_:
        runner, client, bodies = menu_runner(pathlib.Path(tmp_), [HALF])
        assert runner.check_menu(UNSCOPED, bodies, pathlib.Path(tmp_) / "m.txt", **{**kw, "retries": 1}) == run.EXIT_MENU_NOT_READY and client.probes == 2
    with tempfile.TemporaryDirectory() as tmp_:
        runner, client, bodies = menu_runner(pathlib.Path(tmp_), [])
        assert runner.check_menu(UNSCOPED, bodies, pathlib.Path(tmp_) / "m.txt", **{**kw, "retries": 1}) == run.EXIT_MENU_NOT_READY
        assert (pathlib.Path(tmp_) / "m.txt.not-ready").read_text().startswith("(no request body seen)")
    with tempfile.TemporaryDirectory() as tmp_:
        runner, client, bodies = menu_runner(pathlib.Path(tmp_), [NAME_ONLY])
        stale = bodies / "request-000.json"
        stale.write_text(json.dumps({"tools": [{"name": "load_skill", "description": READY}]}))
        os.utime(stale, (time.time() - 3600, time.time() - 3600))
        assert runner.check_menu(UNSCOPED, bodies, pathlib.Path(tmp_) / "m.txt", **{**kw, "retries": 1}) == run.EXIT_MENU_NOT_READY
    with tempfile.TemporaryDirectory() as tmp_:
        runner, client, bodies = menu_runner(pathlib.Path(tmp_), [skills_menu("- fo-standards: Team standards", "- cx-standards: Team standards")])
        assert runner.check_menu(rules.DATA / "skills-vague", bodies, pathlib.Path(tmp_) / "m.txt", **kw) == 0
        runner, client, bodies = menu_runner(subdir(pathlib.Path(tmp_), "x"), [READY])
        assert runner.check_menu(rules.DATA / "skills-vague", bodies, pathlib.Path(tmp_) / "n.txt", **{**kw, "retries": 0}) == run.EXIT_MENU_NOT_READY
    with tempfile.TemporaryDirectory() as tmp_:
        runner, client, bodies = menu_runner(pathlib.Path(tmp_), [NAME_ONLY, READY], max_spend=0.00001)
        assert runner.check_menu(UNSCOPED, bodies, pathlib.Path(tmp_) / "m.txt", **kw) == run.EXIT_SPEND and client.probes == 1
    with tempfile.TemporaryDirectory() as tmp_:
        runner, client, bodies = menu_runner(pathlib.Path(tmp_), [READY])
        mc = {"skills_dir": UNSCOPED, "bodies_dir": bodies, "menu_out": pathlib.Path(tmp_) / "menu-x.txt", **kw}
        assert runner.run(1, warmup=True, menu_check=mc) == 0
        assert client.probes == 1 and len(read(runner.warmup_path)) == 1 and len(read(runner.out)) == 6 and (pathlib.Path(tmp_) / "menu-x.txt").exists()
        assert read(runner.probe_path)[0]["startedAt"] < read(runner.warmup_path)[0]["startedAt"], "the menu check must come before the warm-up"
    ok("menu check: name-only menus are re-probed (4 retries) until ready, then the verified menu is written; a menu that never lists the skills with descriptions stops the stack; stale bodies, missing bodies, wrong descriptions, probe cost in the spend guard")


# ---------------------------------------------------------------- analysis

FIN_NONE = FINANCE_OK.replace("FIN-MEMO", "Memo")
SUP_NONE = SUPPORT_OK.replace("Hi Alice,", "Hello,")
SUP_EUR = SUPPORT_OK.replace("$1,234.56", "$1,234.56 (EUR 1.139,80)")
FOS, CXS = "finance-memos", "support-replies"


def synth(arm: str, wording: str, inc: int) -> tuple[str, str, list[dict], list[dict]]:
    """(finance doc, support doc, skill loads per turn, peer calls per turn) of the synthetic attempt with known outcomes."""
    fin, sup, first = FINANCE_OK, SUPPORT_OK, {"seq-fin-first": FOS, "seq-sup-first": CXS}.get(wording)
    names = ("fo-standards", "cx-standards") if arm == "one-skills-vague" else (FOS, CXS)
    f_name, s_name = names
    seq = wording.startswith("seq")
    if seq:
        order = (f_name, s_name) if wording == "seq-fin-first" else (s_name, f_name)
        loads = [{order[0]: 1}, {order[1]: 1}]
        peers = [{"FinanceAgent": 1}, {"SupportAgent": 1}] if wording == "seq-fin-first" else [{"SupportAgent": 1}, {"FinanceAgent": 1}]
    else:
        loads, peers = [{f_name: 1, s_name: 1}], [{"FinanceAgent": 1, "SupportAgent": 1}]
    if arm == "one-prompt":
        loads, peers = [{}] * len(loads), [{}] * len(loads)
    elif arm != "peers":
        peers = [{}] * len(loads)
    if arm in ("one-skills-scoped", "one-prompt"):
        return fin, sup, loads, peers
    if arm == "one-skills" and wording == "implicit":
        if inc in (1, 2):
            return FIN_NONE, SUP_NONE, [{}], peers
        if inc == 3:
            return fin, SUPPORT_OK.replace("The Support Team", "Thanks"), [{f_name: 1}], peers
    if arm == "one-skills" and wording == "seq-fin-first" and inc in (1, 2):
        return fin, SUP_EUR, [loads[0], {}], peers
    if arm == "one-skills-vague" and wording == "implicit":
        return FIN_NONE, SUP_NONE, [{}], peers
    if arm == "peers":
        if wording == "explicit" and inc == 6:
            return fin, SUPPORT_OK.replace("The Support Team", "Thanks"), loads, [{"FinanceAgent": 1}]
        return fin, sup, loads, peers
    return fin, sup, loads, peers


def synth_record(arm: str, model: str, wording: str, inc: int) -> dict:
    finance, support, loads, peers = synth(arm, wording, inc)
    spec = {**case(), "secondDocument": {"seq-fin-first": "support", "seq-sup-first": "finance"}.get(wording)}
    total: dict[str, int] = {}
    for turn in loads:
        for name, n in turn.items():
            total[name] = total.get(name, 0) + n
    peer_total: dict[str, int] = {}
    for turn in peers:
        for name, n in turn.items():
            peer_total[name] = peer_total.get(name, 0) + n
    return {"arm": arm, "model": model, "wording": wording, "taskId": f"st-i{inc}-{wording}", "incident": inc, "repeat": 0,
            "status": "ok", "grade": grade_docs(finance, support, spec), "secondDocument": spec["secondDocument"],
            "skillLoads": total, "skillLoadsByTurn": loads, "skillLoadsSource": "tap", "skillLoadsAgree": True,
            "peerCalls": peer_total, "peerCallsByTurn": peers, "usage": {"costUsd": 0.02 + inc / 100, "llmCalls": 4},
            "turnSeconds": 5.0 + inc}


def test_analysis_numbers() -> None:
    assert abs(analyze.wilson(8, 10)[0] - 0.4902) < 1e-3 and abs(analyze.wilson(8, 10)[1] - 0.9433) < 1e-3
    assert abs(analyze.wilson(0, 10)[0]) < 1e-12 and abs(analyze.wilson(10, 10)[1] - 1.0) < 1e-12 and analyze.wilson(0, 0) is None
    assert abs(analyze.fisher_exact(3, 5, 0, 5) - 120 / 720) < 1e-12 and analyze.fisher_exact(5, 10, 5, 10) == 1.0
    assert analyze.fisher_exact(10, 10, 0, 10) < 1e-4
    assert analyze.sign_test(0, 5) == 2 / 32 and analyze.sign_test(0, 0) == 1.0 and analyze.sign_test(3, 3) == 1.0
    assert abs(analyze.sign_test(1, 7) - 2 * (1 + 8) / 256) < 1e-12
    ok("analysis: Wilson, Fisher and sign test against hand-computed values")


def test_analysis() -> None:
    m = "claude-sonnet-5-5"
    arm_names = ("one-skills", "one-skills-scoped", "one-skills-vague", "one-prompt", "peers")
    recs = [synth_record(arm, m, w, inc) for arm in arm_names for w in ("explicit", "implicit", "seq-fin-first", "seq-sup-first") for inc in range(1, 7)]
    with tempfile.TemporaryDirectory() as tmp_:
        tmp = pathlib.Path(tmp_)
        for arm in arm_names:
            (tmp / f"{arm}__{m}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs if r["arm"] == arm))
        (tmp / f"tap-peers__{m}.jsonl").write_text("{}\n")
        (tmp / f"peers__{m}.infra-errors.jsonl").write_text(json.dumps({"arm": "peers", "status": "timeout"}) + "\n")
        (tmp / f"peers__{m}.warmup.jsonl").write_text(json.dumps({"arm": "peers", "status": "ok"}) + "\n")
        (tmp / f"one-skills__{m}.menu-probe.jsonl").write_text(json.dumps({"arm": "one-skills", "status": "ok"}) + "\n")
        (tmp / f"peers__{m}.jsonl").open("a").write(json.dumps({**recs[-1], "status": "error"}) + "\n")
        res = analyze.analyse(tmp)
        assert res["records"] == 120 and res["infraErrors"] == 1 and res["warmups"] == 1 and res["menuProbes"] == 1
        assert res["arms"] == list(arm_names)
        g = {(x["arm"], x["wording"]): x for x in res["groups"]}
        assert {w for _, w in g} == {"explicit", "implicit", "seq-fin-first", "seq-sup-first", "all"} and len(g) == 25
        o = g[("one-skills", "all")]
        assert o["attempts"] == 24 and o["attemptsCompliant"]["k"] == 19 and o["attemptsCompliant"]["n"] == 24
        assert o["attemptsWithContamination"]["k"] == 2 and o["attemptsWithContamination"]["n"] == 24
        assert o["contaminations"]["support.eur"] == 2 and o["contaminations"]["support.noApology"] == 0
        assert o["documents"]["n"] == 48 and o["rulesNonIndependent"]["n"] == 288
        imp = g[("one-skills", "implicit")]
        assert imp["attemptsCompliant"]["k"] == 3 and imp["skillPattern"]["none"]["attempts"] == 2
        assert imp["skillPattern"]["none"]["compliant"]["k"] == 0 and imp["skillPattern"]["finance only"]["attempts"] == 1
        assert imp["skillPattern"]["both"]["attempts"] == 3 and imp["skillPattern"]["both"]["compliant"]["k"] == 3
        assert imp["ruleFailures"]["F4"] == 2 and imp["ruleFailures"]["S4"] == 2 and imp["ruleFailures"]["S5"] == 1
        seq = g[("one-skills", "seq-fin-first")]
        assert seq["attemptsCompliant"]["k"] == 4 and seq["firstDocument"]["compliant"]["k"] == 6
        assert seq["secondDocument"]["compliant"]["k"] == 4 and seq["secondDocument"]["contaminated"]["k"] == 2
        assert seq["secondDocument"]["contaminations"] == {"support.eur": 2} and seq["firstDocument"]["contaminated"]["k"] == 0
        assert seq["secondDocument"]["ruleFailures"] == {"S1": 2}
        ss = seq["sequenceSkills"]
        assert ss["turn1"] == {"first only": 6} and ss["secondLoadedInTurn2"]["k"] == 4 and ss["secondLoadedInTurn2"]["n"] == 6
        assert ss["afterTurn2"]["both"]["attempts"] == 4 and ss["afterTurn2"]["both"]["compliant"]["k"] == 4
        assert ss["afterTurn2"]["first only"]["attempts"] == 2 and ss["afterTurn2"]["first only"]["compliant"]["k"] == 0
        assert ss["afterTurn2"]["first only"]["secondDocument"]["k"] == 0 and ss["afterTurn2"]["both"]["secondDocument"]["k"] == 4
        sup_first = g[("one-skills", "seq-sup-first")]
        assert sup_first["firstDocument"]["compliant"]["n"] == 6 and sup_first["sequenceSkills"]["turn1"] == {"first only": 6}
        assert sup_first["sequenceSkills"]["afterTurn2"]["both"]["attempts"] == 6
        assert "firstDocument" not in g[("one-skills", "explicit")] and "sequenceSkills" not in g[("one-skills", "implicit")]
        v = g[("one-skills-vague", "implicit")]
        assert v["attemptsCompliant"]["k"] == 0 and v["skillPattern"]["none"]["attempts"] == 6
        assert g[("one-skills-vague", "explicit")]["skillPattern"]["both"]["attempts"] == 6, "fo-standards/cx-standards are not mapped to teams"
        assert g[("one-skills-vague", "seq-fin-first")]["sequenceSkills"]["afterTurn2"]["both"]["attempts"] == 6
        assert g[("one-skills-vague", "seq-fin-first")]["sequenceSkills"]["turn1"] == {"first only": 6}
        p = g[("peers", "all")]
        assert p["attempts"] == 24 and p["attemptsCompliant"]["k"] == 23 and p["peerPattern"]["both"]["attempts"] == 23
        assert p["peerPattern"]["finance only"]["attempts"] == 1 and "skillPattern" not in p
        assert g[("peers", "seq-fin-first")]["peerPatternByTurn"] == [{"finance only": 6}, {"support only": 6}]
        assert g[("peers", "seq-sup-first")]["peerPatternByTurn"] == [{"support only": 6}, {"finance only": 6}]
        assert "peerPattern" not in o and "skillPattern" not in g[("one-prompt", "all")]
        assert g[("one-skills-scoped", "all")]["attemptsCompliant"]["k"] == 24 and g[("one-prompt", "all")]["attemptsCompliant"]["k"] == 24
        assert g[("one-skills-scoped", "all")]["attemptsWithContamination"]["k"] == 0 and abs(g[("one-skills", "all")]["costUsdMedian"] - 0.055) < 1e-9
        comps = {(c["wording"], c["arm"], c["against"]): c for c in res["comparisons"]}
        expected_pairs = {("one-skills", "peers"), ("one-skills-scoped", "peers"), ("one-skills-vague", "peers"), ("one-prompt", "peers"),
                          ("one-skills", "one-skills-scoped"), ("one-skills", "one-prompt"), ("one-skills-vague", "one-skills")}
        assert {(a, b) for w, a, b in comps if w == "all"} == expected_pairs and len(comps) == 5 * 7
        c = comps[("all", "one-skills", "one-skills-scoped")]
        assert (c["arm_k"], c["arm_n"], c["against_k"], c["against_n"]) == (19, 24, 24, 24)
        assert abs(c["pFisher"] - analyze.fisher_exact(19, 24, 24, 24)) < 1e-12 and 0.02 < c["pFisher"] < 0.06
        assert c["paired"] == {"pairs": 24, "onlyArm": 0, "onlyAgainst": 5, "both": 19, "neither": 0, "pSign": 2 / 32}
        c = comps[("implicit", "one-skills-vague", "one-skills")]
        assert (c["arm_k"], c["against_k"]) == (0, 3) and c["paired"] == {"pairs": 6, "onlyArm": 0, "onlyAgainst": 3, "both": 0, "neither": 3, "pSign": 0.25}
        assert comps[("explicit", "one-skills", "peers")]["paired"]["onlyArm"] == 1 and comps[("explicit", "one-skills", "peers")]["paired"]["onlyAgainst"] == 0
        md = analyze.markdown(res)
        for needle in ("19/24 (79%", "Sequential wordings: first and second document", "second team's skill loaded in turn 2",
                       "Paired by incident", "one-skills-vague", "seq-sup-first", "Peers called per turn", "Pairwise comparisons",
                       "non-independent", "1 menu probes", "Supporting detail"):
            assert needle in md, needle
        assert json.loads(json.dumps(res))["groups"][0]["attemptsCompliant"]["ci95"][0] > 0
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            assert analyze.main([str(tmp), "--json"]) == 0
        assert json.loads(printed.getvalue())["records"] == 120
    ok("analysis: by wording; first and second document; skill loads per turn; vague skills mapped to teams; peers per turn; comparisons and paired view match hand counts")


# ---------------------------------------------------------------- the script

def run_script(env_extra: dict, bash: str = "bash", args: tuple = ("12000",)) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), **env_extra}
    return subprocess.run([bash, str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=60, cwd="/")


def test_script() -> None:
    for bash in ("bash", "/bin/bash"):
        assert subprocess.run([bash, "-n", str(SCRIPT)], capture_output=True).returncode == 0
    text = SCRIPT.read_text()
    for banned in ("declare -A", "mapfile", "readarray", "wait -n", ",,}", "^^}", "&>>", "|&", "coproc"):
        assert banned not in text, f"not bash 3.2 compatible: {banned}"
    assert os.access(SCRIPT, os.X_OK)
    assert run_script({}).returncode == 2 and "MAX_SPEND" in run_script({}).stderr
    assert run_script({"MAX_SPEND": "x1"}).returncode == 2 and run_script({"MAX_SPEND": "1.2.3"}).returncode == 2
    refused = run_script({"MAX_SPEND": "5", "BENCH_LLM_UPSTREAM": "http://proxy"})
    assert refused.returncode == 2 and "BENCH_LLM_UPSTREAM" in refused.stderr
    assert run_script({"MAX_SPEND": "5", "ARMS": "bogus"}).returncode == 2
    assert run_script({"MAX_SPEND": "5"}, args=("abc",)).returncode == 2
    for bad in ("bogus", "explicit@9", "explicit+", "all@"):
        refused = run_script({"MAX_SPEND": "5", "DRY_RUN": "1", "CASES": bad})
        assert refused.returncode == 2 and "bad CASES" in refused.stderr, bad
    arms_in_order = ("one-skills", "one-skills-scoped", "one-skills-vague", "one-prompt", "peers")
    for bash in ("bash", "/bin/bash"):
        dry = run_script({"MAX_SPEND": "10", "DRY_RUN": "1", "OUT_NAME": "dry"}, bash)
        assert dry.returncode == 0, dry.stderr
        stacks = [l for l in dry.stdout.splitlines() if l.startswith("stack ")]
        assert len(stacks) == 10 and "spend-cap=$1.0000" in stacks[0]
        assert [re.search(r"arm=(\S+) model=(\S+)", s).groups() for s in stacks] == [
            (a, m) for a in arms_in_order for m in ("claude-sonnet-5-5", "claude-haiku-5-5")]
        assert [re.search(r"tap=(\d+) sam=(\d+)", s).groups() for s in stacks][:3] == [("12001", "12002"), ("12011", "12012"), ("12021", "12022")]
        assert "skills=skills-unscoped" in stacks[0] and "skills=skills-scoped" in stacks[2] and "skills=skills-vague" in stacks[4]
        assert "skills=none" in stacks[6] and "skills=none" in stacks[8]
        assert dry.stdout.count("SAM_FEATURE_SAM_TEMPLATES=false") == 10 and dry.stdout.count("--warmup") == 10
        assert dry.stdout.count("--skills-dir") == 6 and dry.stdout.count("--menu-out") == 6 and dry.stdout.count("tap keeps 6 request bodies") == 6
        assert dry.stdout.count("tap keeps 0 request bodies") == 4 and "menu-one-skills-vague__claude-haiku-5-5.txt" in dry.stdout
        assert "data/skilltest/skills-vague" in dry.stdout and "--menu-retries 4 --menu-wait 15" in dry.stdout
        assert "--repeats 1" in dry.stdout and "--cases all" in dry.stdout and "--max-spend 1.0000" in dry.stdout and "sam-main1104" in dry.stdout
        assert "cases: all (24 tasks)" in dry.stdout
    one = run_script({"MAX_SPEND": "3", "DRY_RUN": "1", "ARMS": "peers one-skills-vague", "MODELS": "claude-haiku-5-5", "REPEATS": "3",
                      "CASES": "implicit+seq-fin-first@1+2", "SAM_BUILD": "sam-x", "OUT_NAME": "o", "TAP_DUMP_BODIES": "9"})
    assert "--repeats 3 --cases implicit+seq-fin-first@1+2" in one.stdout and "spend-cap=$1.5000" in one.stdout
    assert "cases: implicit+seq-fin-first@1+2 (4 tasks)" in one.stdout and "tap keeps 9 request bodies" in one.stdout
    assert "missing binary" in one.stderr and one.returncode == 1
    ok("script: bash -n on 3.2 and current bash, no bash-4 constructs, refusals (exit 2), dry run plan for 10 stacks with menu-check flags")


def main() -> None:
    test_rule_files()
    test_generation()
    test_case_filters()
    test_grader_perfect_and_violations()
    test_grader_contaminations()
    test_grader_missing_and_paths()
    test_grader_decoration_and_fairness()
    test_configs()
    test_skill_load_extraction()
    test_run_attempt_record()
    test_sequential_attempt()
    test_menu_check()
    test_runner_resume_spend_and_infra()
    test_analysis_numbers()
    test_analysis()
    test_script()


if __name__ == "__main__":
    main()
