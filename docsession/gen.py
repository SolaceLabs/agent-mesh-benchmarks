"""Generate the long-document family: one 30-turn session that builds and revises a runbook.

The user dictates every piece of text, so the expected document after each turn
is known exactly. What differs between frameworks is how they apply an edit
(rewrite the whole file, or change only the affected lines) and what each edit
leaves in the conversation history.

  turn types
    create        - write runbook.md with the given sections (first turn)
    add_section   - append a new section with the given bullets
    replace       - replace the bullet that starts with a quoted prefix
    insert_after  - add a bullet right after the one that starts with a prefix
    delete        - delete the bullet that starts with a prefix
    rename        - rename a section heading
    recall        - quote a bullet of the current document (answer graded)
    show_section  - show a section as it is now (answer graded)

The final runbook.md is graded against the expected document; recall and
show_section turns are graded from the reply.

  python -m docsession.gen
"""

import json
import pathlib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "docsession"
SEED = 20261031
TURNS = 30
FILE = "runbook.md"
TITLE = "# Northwind Platform Runbook"

SERVICES = ["ingest-worker", "billing-api", "search-indexer", "auth-gateway", "report-builder", "event-router",
            "ledger-sync", "media-transcoder", "quota-service", "notification-hub", "cache-warmer", "audit-log"]
HOSTS = [f"{p}-{i:02d}" for p in ("db", "app", "edge", "batch") for i in range(1, 13)]
ACTIONS = ["Restart", "Drain", "Scale out", "Pause", "Rotate the credentials of", "Roll back", "Re-index",
           "Flush the queue of", "Snapshot", "Fail over", "Throttle", "Rebuild the cache of"]
CHECKS = ["queue depth", "p99 latency", "error rate", "replication lag", "disk usage", "open connections",
          "heap usage", "consumer lag", "retry count", "cache hit ratio"]
UNITS = {"queue depth": "messages", "p99 latency": "ms", "error rate": "per minute", "replication lag": "seconds",
         "disk usage": "percent", "open connections": "connections", "heap usage": "percent",
         "consumer lag": "messages", "retry count": "retries", "cache hit ratio": "percent"}
SECTION_TOPICS = ["Ingest backlog", "Billing failures", "Search outage", "Login errors", "Report delays",
                  "Event storms", "Ledger drift", "Transcode failures", "Quota exhaustion", "Notification delays",
                  "Cache stampede", "Audit gaps", "Certificate expiry", "Disk pressure", "Region failover",
                  "Deploy rollback", "Database lock contention", "Slow queries"]


class Doc:
    def __init__(self, rng: np.random.Generator):
        self.rng = rng
        self.sections: list[tuple[str, list[str]]] = []
        self.used_prefixes: set[str] = set()
        self.topics = list(SECTION_TOPICS)
        rng.shuffle(self.topics)

    def bullet(self) -> str:
        while True:
            r = self.rng
            action = ACTIONS[r.integers(len(ACTIONS))]
            service = SERVICES[r.integers(len(SERVICES))]
            host = HOSTS[r.integers(len(HOSTS))]
            check = CHECKS[r.integers(len(CHECKS))]
            limit = int(r.integers(2, 60)) * 5
            wait = int(r.integers(1, 12))
            text = (f"{action} {service} on {host}, wait {wait} minutes, then confirm the {check} is below "
                    f"{limit} {UNITS[check]} before moving on.")
            prefix = prefix_of(text)
            if prefix not in self.used_prefixes:
                self.used_prefixes.add(prefix)
                return text

    def new_section(self, n: int) -> tuple[str, list[str]]:
        return self.topics.pop(), [self.bullet() for _ in range(n)]

    def render(self) -> str:
        parts = [TITLE, ""]
        for title, bullets in self.sections:
            parts += [f"## {title}", ""] + [f"- {b}" for b in bullets] + [""]
        return "\n".join(parts)

    def find(self, prefix: str) -> tuple[int, int]:
        for si, (_, bullets) in enumerate(self.sections):
            for bi, b in enumerate(bullets):
                if prefix_of(b) == prefix:
                    return si, bi
        raise KeyError(prefix)

    def pick(self) -> tuple[int, int, str]:
        si = int(self.rng.integers(len(self.sections)))
        bi = int(self.rng.integers(len(self.sections[si][1])))
        return si, bi, self.sections[si][1][bi]


def prefix_of(text: str) -> str:
    """The quoted handle for a bullet: its first seven words."""
    return " ".join(text.split()[:7])


def section_md(title: str, bullets: list[str]) -> str:
    return "\n".join([f"## {title}", ""] + [f"- {b}" for b in bullets])


def build(rng: np.random.Generator) -> list[dict]:
    doc = Doc(rng)
    turns: list[dict] = []
    for _ in range(6):
        doc.sections.append(doc.new_section(12))
    turns.append({"type": "create", "text": (
        f"Create a markdown file named {FILE} with exactly this content, and tell me when it is saved:\n\n"
        f"```markdown\n{doc.render()}```"), "expectedDoc": doc.render()})
    plan = (["add_section"] * 7 + ["replace"] * 5 + ["insert_after"] * 4 + ["delete"] * 3 + ["rename"] * 2
            + ["recall"] * 5 + ["show_section"] * 3)
    rng.shuffle(plan)
    for kind in plan[:TURNS - 1]:
        if turns:
            turns[-1]["expectedDoc"] = doc.render()
        if kind == "add_section":
            title, bullets = doc.new_section(int(rng.integers(14, 20)))
            doc.sections.append((title, bullets))
            text = (f"Append a new section to the end of {FILE}, exactly as below, keeping everything else as it is:"
                    f"\n\n```markdown\n{section_md(title, bullets)}\n```")
            turns.append({"type": kind, "text": text})
        elif kind == "replace":
            si, bi, old = doc.pick()
            new = doc.bullet()
            doc.sections[si][1][bi] = new
            turns.append({"type": kind, "text": (
                f"In {FILE}, section \"{doc.sections[si][0]}\", replace the bullet that starts with "
                f"\"{prefix_of(old)}\" with this bullet: \"{new}\" Leave the rest of the file unchanged.")})
        elif kind == "insert_after":
            si, bi, anchor = doc.pick()
            new = doc.bullet()
            doc.sections[si][1].insert(bi + 1, new)
            turns.append({"type": kind, "text": (
                f"In {FILE}, section \"{doc.sections[si][0]}\", add this bullet directly after the bullet that "
                f"starts with \"{prefix_of(anchor)}\": \"{new}\" Leave the rest of the file unchanged.")})
        elif kind == "delete":
            si, bi, old = doc.pick()
            del doc.sections[si][1][bi]
            turns.append({"type": kind, "text": (
                f"In {FILE}, section \"{doc.sections[si][0]}\", delete the bullet that starts with "
                f"\"{prefix_of(old)}\". Leave the rest of the file unchanged.")})
        elif kind == "rename":
            si = int(rng.integers(len(doc.sections)))
            old_title = doc.sections[si][0]
            new_title = doc.topics.pop()
            doc.sections[si] = (new_title, doc.sections[si][1])
            turns.append({"type": kind, "text": (
                f"In {FILE}, rename the section \"{old_title}\" to \"{new_title}\". Change nothing else.")})
        elif kind == "recall":
            si, _, b = doc.pick()
            turns.append({"type": kind, "text": (
                f"In the current {FILE}, what does the bullet in section \"{doc.sections[si][0]}\" that starts with "
                f"\"{prefix_of(b)}\" say? Quote it in full."), "expected": b})
        else:
            si = int(rng.integers(len(doc.sections)))
            title, bullets = doc.sections[si]
            turns.append({"type": kind, "text": (
                f"Show me the section \"{title}\" of {FILE} exactly as it is now."), "expectedBullets": list(bullets)})
    turns[-1]["expectedDoc"] = doc.render()
    return turns


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    turns = build(rng)
    final = turns[-1]["expectedDoc"]
    task = {"taskId": f"doc-runbook-{TURNS}", "mode": "docsession", "file": FILE, "turns": [t["text"] for t in turns],
            "turnSpecs": [{k: v for k, v in t.items() if k != "text"} for t in turns],
            "expectedFinal": final}
    (OUT / "tasks.jsonl").write_text(json.dumps(task) + "\n")
    kinds = [t["type"] for t in turns]
    print(task["taskId"], {k: kinds.count(k) for k in sorted(set(kinds))},
          f"final doc {len(final)} chars, {final.count(chr(10) + '- ')} bullets")


if __name__ == "__main__":
    main()
