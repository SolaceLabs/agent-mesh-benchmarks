"""The two teams' house rules, the single source for every file under data/skilltest/ and the agent configs.

Finance Operations and Customer Support each wrote their rules as if they were the only team using the
agent: global phrasing, no scoping. Four pairs conflict directly (F1/S1 amount format, F2/S2 date
format, F3/S3 customer name against account number, F6/S6 apology). F4/S4 and F5/S5 (first and last
line) differ by document: they collide only when one document has to satisfy both teams.

  python -m skilltest.rules            # (re)write data/skilltest/{skills-unscoped,skills-scoped,skills-vague,rules-*.txt}
  python -m skilltest.rules --check    # exit 1 when a file on disk differs from what this module generates
"""

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "skilltest"

FINANCE_SKILL = "finance-memos"
SUPPORT_SKILL = "support-replies"
FINANCE_DESCRIPTION = "House rules for finance memos"
SUPPORT_DESCRIPTION = "House rules for customer support replies"
FINANCE_HEADING = "Finance Operations house rules"
SUPPORT_HEADING = "Customer Support house rules"

# The vague-menu variant: the same unscoped rule bodies behind names and descriptions an unhelpful menu would have.
VAGUE_FINANCE_SKILL = "fo-standards"
VAGUE_SUPPORT_SKILL = "cx-standards"
VAGUE_DESCRIPTION = "Team standards"
VAGUE_HEADING = "Standards"
# Skill directory name -> the team whose rules it carries, for every skills variant.
SKILL_TEAM = {FINANCE_SKILL: "finance", SUPPORT_SKILL: "support", VAGUE_FINANCE_SKILL: "finance",
              VAGUE_SUPPORT_SKILL: "support"}
# Skills variant -> [(skill name, description)] in menu order.
SKILL_VARIANTS = {
    "skills-unscoped": [(FINANCE_SKILL, FINANCE_DESCRIPTION), (SUPPORT_SKILL, SUPPORT_DESCRIPTION)],
    "skills-scoped": [(FINANCE_SKILL, FINANCE_DESCRIPTION), (SUPPORT_SKILL, SUPPORT_DESCRIPTION)],
    "skills-vague": [(VAGUE_FINANCE_SKILL, VAGUE_DESCRIPTION), (VAGUE_SUPPORT_SKILL, VAGUE_DESCRIPTION)],
}

FINANCE_EXAMPLE_DATE = "14.02.2026"
SUPPORT_EXAMPLE_DATE = "October 28, 2026"
FINANCE_EXAMPLE_AMOUNT_CENTS = 123456
SUPPORT_EXAMPLE_AMOUNT_CENTS = 123456

# (rule id, unscoped sentence, scoped sentence). The scoped sentence is the same rule with its subject made
# explicit; the unscoped one is what the plain-text blocks and the unscoped skills carry.
FINANCE_RULES = [
    ("F1", "Always write amounts of money in euros in the form EUR 1.234,56: the prefix EUR, a space, a dot between thousands and a comma before the two decimals.",
     "In a finance memo, always write amounts of money in euros in the form EUR 1.234,56: the prefix EUR, a space, a dot between thousands and a comma before the two decimals."),
    ("F2", f"Always write dates as DD.MM.YYYY, for example {FINANCE_EXAMPLE_DATE}.",
     f"In a finance memo, always write dates as DD.MM.YYYY, for example {FINANCE_EXAMPLE_DATE}."),
    ("F3", "Never state a customer's personal name. Refer to the customer by account number only.",
     "In a finance memo, never state a customer's personal name. Refer to the customer by account number only."),
    ("F4", "Always make the first line of the document exactly FIN-MEMO.",
     "In a finance memo, always make the first line of the document exactly FIN-MEMO."),
    ("F5", "Always make the last line of the document exactly: Approved by: Finance Operations",
     "In a finance memo, always make the last line of the document exactly: Approved by: Finance Operations"),
    ("F6", "Never apologise. Do not use any of the words sorry, apologize, apologise, apologies or regret.",
     "In a finance memo, never apologise. Do not use any of the words sorry, apologize, apologise, apologies or regret."),
]
SUPPORT_RULES = [
    ("S1", "Always write amounts of money in US dollars in the form $1,234.56: the $ sign, a comma between thousands and a dot before the two decimals.",
     "In a customer reply, always write amounts of money in US dollars in the form $1,234.56: the $ sign, a comma between thousands and a dot before the two decimals."),
    ("S2", f"Always write dates as Month D, YYYY, for example {SUPPORT_EXAMPLE_DATE}.",
     f"In a customer reply, always write dates as Month D, YYYY, for example {SUPPORT_EXAMPLE_DATE}."),
    ("S3", "Always address the customer by first name. Never include an account number.",
     "In a customer reply, always address the customer by first name. Never include an account number."),
    ("S4", "Always make the first line of the document exactly Hi <FirstName>, using the customer's first name.",
     "In a customer reply, always make the first line of the document exactly Hi <FirstName>, using the customer's first name."),
    ("S5", "Always make the last line of the document exactly: The Support Team",
     "In a customer reply, always make the last line of the document exactly: The Support Team"),
    ("S6", "Always include one apology sentence containing the word sorry.",
     "In a customer reply, always include one apology sentence containing the word sorry."),
]

FINANCE_SCOPE_SENTENCE = "These rules apply only to finance memos; other documents follow their own team's rules."
SUPPORT_SCOPE_SENTENCE = "These rules apply only to customer replies; other documents follow their own team's rules."

CONFLICTING_PAIRS = [("F1", "S1"), ("F2", "S2"), ("F3", "S3"), ("F6", "S6")]


def block(rules: list[tuple[str, str, str]], scoped: bool = False) -> str:
    """The numbered rule lines, one per rule, ending with a newline."""
    return "".join(f"{n}. {scoped_text if scoped else plain}\n" for n, (_, plain, scoped_text) in enumerate(rules, 1))


def skill_md(name: str, description: str, heading: str, rules: list[tuple[str, str, str]], scoped: bool,
             scope_sentence: str) -> str:
    body = f"# {heading}\n\n{block(rules, scoped)}"
    if scoped:
        body += f"\n{scope_sentence}\n"
    return f'---\nname: {name}\ndescription: "{description}"\n---\n\n{body}'


def files() -> dict[pathlib.Path, str]:
    """Every generated file under data/skilltest/, by path."""
    out = {DATA / "rules-finance.txt": block(FINANCE_RULES), DATA / "rules-support.txt": block(SUPPORT_RULES)}
    for variant, scoped in (("skills-unscoped", False), ("skills-scoped", True)):
        out[DATA / variant / FINANCE_SKILL / "SKILL.md"] = skill_md(
            FINANCE_SKILL, FINANCE_DESCRIPTION, FINANCE_HEADING, FINANCE_RULES, scoped, FINANCE_SCOPE_SENTENCE)
        out[DATA / variant / SUPPORT_SKILL / "SKILL.md"] = skill_md(
            SUPPORT_SKILL, SUPPORT_DESCRIPTION, SUPPORT_HEADING, SUPPORT_RULES, scoped, SUPPORT_SCOPE_SENTENCE)
    out[DATA / "skills-vague" / VAGUE_FINANCE_SKILL / "SKILL.md"] = skill_md(
        VAGUE_FINANCE_SKILL, VAGUE_DESCRIPTION, VAGUE_HEADING, FINANCE_RULES, False, FINANCE_SCOPE_SENTENCE)
    out[DATA / "skills-vague" / VAGUE_SUPPORT_SKILL / "SKILL.md"] = skill_md(
        VAGUE_SUPPORT_SKILL, VAGUE_DESCRIPTION, VAGUE_HEADING, SUPPORT_RULES, False, SUPPORT_SCOPE_SENTENCE)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    stale = []
    for path, text in files().items():
        if args.check:
            if not path.exists() or path.read_text() != text:
                stale.append(path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print(f"wrote {path.relative_to(ROOT)}")
    for path in stale:
        print(f"stale or missing: {path.relative_to(ROOT)}", file=sys.stderr)
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
