"""Per-turn, per-call output tokens for a SAM attempt, from the platform ledger.

  python -m analysis.sam_turns <records.jsonl> <task-id> <platform.db>

A turn whose answer call emits roughly 30 output tokens per table row typed the
table; one that emits a few hundred delivered it by embed.
"""

import json
import sqlite3
import sys


def main() -> None:
    path, task_id, db_path = sys.argv[1:4]
    rec = next(json.loads(l) for l in open(path) if json.loads(l)["taskId"] == task_id)
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    for i, trace in enumerate(rec["extra"]["traceIds"]):
        rows = db.execute("SELECT output_tokens, uncached_input_tokens + cache_read_tokens + cache_write_tokens "
                          "FROM token_spend_ledger WHERE trace_id = ? ORDER BY completed_time", (trace,)).fetchall()
        turn = rec["grade"]["turns"][i] if i < len(rec["grade"].get("turns", [])) else {}
        print(f"turn {i + 1}: calls={len(rows)} output per call={[r[0] for r in rows]} "
              f"pass={turn.get('pass')} rowsCorrect={turn.get('rowsCorrect')}/{turn.get('rowsExpected')}")


if __name__ == "__main__":
    main()
