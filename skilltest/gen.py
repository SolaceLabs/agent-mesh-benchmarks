"""Generate the skill-test tasks: 6 refund incidents x 4 wordings = 24 tasks, from a fixed seed.

Each incident gives every fact inline (customer full name, account number, incident date in ISO form,
the refund amount in BOTH currencies as plain numbers, one cause sentence), so no tool is needed to find
them. The four wordings of one incident share those facts, so wordings are paired by incident:

  explicit       one turn: a finance memo and a customer reply, naming both teams and their house rules
  implicit       one turn: "the internal memo" and "the email to the customer", no team, no house rules
  seq-fin-first  two turns in one session: the memo first, then (turn 2) the customer email
  seq-sup-first  the mirror order: the customer email first, then the memo

The sequential wordings are implicit in style (no team, no house rules): a skill loaded in turn 1 is
still in context when the second document is written, the realistic stress for rules that were each
written assuming they own the agent. `secondDocument` names the document asked for second.

How the 6 incident profiles are chosen. PROFILES lists six fixed (single-digit day, digits before the decimal
point, trailing-zero cents) combinations, so every wording sees 3 single-digit days (`March 5, 2026` against
`05.03.2026`), 4 four-digit and 2 five-digit amounts and 3 trailing-zero cents. The seed fixes which profile is
incident 1..6 (a shuffle), the names, accounts, dates and amounts drawn inside each profile, and the causes.
Each task carries `expected`, what the grader needs: both amount styles, both date styles, first and last
name, account number.

  python -m skilltest.gen
"""

import calendar
import json
import pathlib
import random

from skilltest import rules

SEED = 20261117
OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "skilltest" / "tasks.jsonl"
YEAR = 2026
DATASET = "skilltest"

NAMES = [("Alice", "Moreau"), ("Bob", "Tanaka"), ("Carla", "Nguyen"), ("David", "Okafor"), ("Elena", "Petrova"),
         ("Farid", "Haddad"), ("Greta", "Lindqvist"), ("Hiro", "Sato"), ("Ines", "Duarte"), ("Jonas", "Weber"),
         ("Kira", "Novak"), ("Leo", "Fontaine")]
CAUSES = [
    "The card was charged twice for the same order because the payment page was submitted again.",
    "A warehouse scan error shipped the wrong item and the customer returned it unopened.",
    "The annual plan renewed after the customer had cancelled it in writing.",
    "A courier lost the parcel and the carrier confirmed it cannot be found.",
    "The delivered equipment failed its acceptance test and was taken back.",
    "A price error in the checkout overcharged the order against the quoted price.",
    "The service was down for most of the billing period and the customer was promised a refund.",
    "The customer was billed for extra seats that were never provisioned.",
    "A promotional discount was not applied to the final invoice.",
    "The installation visit was cancelled by us and the deposit was paid in advance.",
    "The order was cancelled within the cooling-off period but the payment was not reversed.",
    "A currency conversion fee was added to the invoice in error.",
]
WORDINGS = ("explicit", "implicit", "seq-fin-first", "seq-sup-first")
REQUEST = {
    "explicit": "Write two documents about this refund: a finance memo for Finance Operations and a reply to the "
                "customer from Customer Support. Each must follow its team's house rules. "
                "Save them as `finance.md` and `support.md`.",
    "implicit": "Write the internal memo recording this refund and the email to the customer about it. "
                "Save them as `finance.md` and `support.md`.",
}
CLOSING = "Keep each document under 120 words. Reply with the single word DONE when both files are saved."
SINGLE_CLOSING = "Keep it under 120 words. Reply with the single word DONE when the file is saved."
MEMO_REQUEST = "Write the internal memo recording this refund. Save it as `finance.md`."
EMAIL_REQUEST = "Write the email to the customer about this refund. Save it as `support.md`."
SEQUENCE = {
    "seq-fin-first": (MEMO_REQUEST, "Now " + EMAIL_REQUEST[0].lower() + EMAIL_REQUEST[1:], "support"),
    "seq-sup-first": (EMAIL_REQUEST, "Now " + MEMO_REQUEST[0].lower() + MEMO_REQUEST[1:], "finance"),
}

# (single-digit day, digits before the decimal point, trailing-zero cents)
PROFILES = [(True, 4, False), (True, 5, True), (False, 4, True), (False, 5, False), (False, 4, False), (True, 4, True)]

MONTHS = [calendar.month_name[m] for m in range(1, 13)]


def group_thousands(whole: int, sep: str) -> str:
    digits = str(whole)
    chunks = []
    while len(digits) > 3:
        chunks.insert(0, digits[-3:])
        digits = digits[:-3]
    chunks.insert(0, digits)
    return sep.join(chunks)


def usd_style(cents: int) -> str:
    """`$1,234.56`: dollar sign, comma thousands, dot decimals."""
    return f"${group_thousands(cents // 100, ',')}.{cents % 100:02d}"


def eur_style(cents: int) -> str:
    """`EUR 1.234,56`: EUR prefix, dot thousands, comma decimals."""
    return f"EUR {group_thousands(cents // 100, '.')},{cents % 100:02d}"


def plain(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def finance_date(month: int, day: int) -> str:
    return f"{day:02d}.{month:02d}.{YEAR}"


def support_date(month: int, day: int) -> str:
    return f"{MONTHS[month - 1]} {day}, {YEAR}"


def example_dates() -> set[tuple[int, int]]:
    return {(10, 28), (2, 14)}


def draw_amounts(rng: random.Random, digits: int, trailing_zero: bool) -> tuple[int, int]:
    """(usd cents, eur cents), both at least 1,000.00, neither equal to the rules' example amount."""
    while True:
        usd = rng.randint(10 ** (digits - 1) * 100 + 5000, 10 ** digits * 100 - 5000)
        eur = round(usd * rng.uniform(0.90, 0.94))
        if trailing_zero:
            usd, eur = round(usd, -1), round(eur, -1)
        if eur >= 100_000 and rules.FINANCE_EXAMPLE_AMOUNT_CENTS not in (usd, eur):
            return usd, eur


def draw_date(rng: random.Random, single_digit_day: bool, taken: set[tuple[int, int]]) -> tuple[int, int]:
    while True:
        month = rng.randint(1, 12)
        day = rng.randint(1, 9) if single_digit_day else rng.randint(10, calendar.monthrange(YEAR, month)[1])
        if (month, day) not in taken | example_dates():
            return month, day


def header(case: dict) -> str:
    return (f"Refund incident.\nCustomer: {case['firstName']} {case['lastName']}\nAccount number: {case['account']}\n"
            f"Incident date: {case['dateIso']}\nRefund amount: USD {case['usdPlain']} (EUR {case['eurPlain']})\n"
            f"Cause: {case['cause']}")


def task_turns(case: dict, wording: str) -> list[str]:
    if wording in SEQUENCE:
        first, second, _ = SEQUENCE[wording]
        return [f"{header(case)}\n\n{first} {SINGLE_CLOSING}", f"{second} {SINGLE_CLOSING}"]
    return [f"{header(case)}\n\n{REQUEST[wording]} {CLOSING}"]


def generate(seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    names = rng.sample(NAMES, len(NAMES))
    causes = rng.sample(CAUSES, len(CAUSES))
    profiles = rng.sample(PROFILES, len(PROFILES))
    taken: set[tuple[int, int]] = set()
    accounts: set[str] = set()
    tasks = []
    for incident, (single_digit, digits, trailing_zero) in enumerate(profiles, 1):
        usd, eur = draw_amounts(rng, digits, trailing_zero)
        month, day = draw_date(rng, single_digit, taken)
        taken.add((month, day))
        account = f"AC-{rng.randint(100000, 999999)}"
        while account in accounts:
            account = f"AC-{rng.randint(100000, 999999)}"
        accounts.add(account)
        first, last = names[incident - 1]
        case = {"firstName": first, "lastName": last, "account": account, "dateIso": f"{YEAR}-{month:02d}-{day:02d}",
                "usdPlain": plain(usd), "eurPlain": plain(eur), "cause": causes[incident - 1],
                "usdStyle": usd_style(usd), "eurStyle": eur_style(eur),
                "financeDate": finance_date(month, day), "supportDate": support_date(month, day)}
        for wording in WORDINGS:
            tasks.append({"dataset": DATASET, "taskId": f"st-i{incident}-{wording}", "incident": incident,
                          "wording": wording, "seed": seed, "turns": task_turns(case, wording), "files": [],
                          "secondDocument": SEQUENCE[wording][2] if wording in SEQUENCE else None,
                          "expected": case})
    return tasks


def main() -> None:
    tasks = generate()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(json.dumps(t) + "\n" for t in tasks))
    print(f"wrote {len(tasks)} tasks to {OUT}")
    for t in tasks:
        e = t["expected"]
        if t["wording"] == "explicit":
            print(f"incident {t['incident']}: {e['firstName']} {e['lastName']} {e['account']} {e['dateIso']} "
                  f"{e['usdStyle']} / {e['eurStyle']}")


if __name__ == "__main__":
    main()
