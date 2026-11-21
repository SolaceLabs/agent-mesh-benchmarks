"""Move records that ended on an infrastructure error (API rate limiting, HTTP 429) out of a
records file into <file>.infra-errors.jsonl, so averages exclude them and a resumed run re-does
those attempts. Framework errors (e.g. a 400 'prompt is too long') stay in the file.

  python scripts/split_infra_errors.py <records.jsonl>...
"""
import json
import pathlib
import sys

MARKERS = ("Error code: 429", "RateLimitError", "rate-limiting requests", "rate_limit_error")


def infra(rec: dict) -> bool:
    return rec.get("status") == "error" and any(m in (rec.get("error") or "") for m in MARKERS)


for name in sys.argv[1:]:
    path = pathlib.Path(name)
    recs = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    bad = [r for r in recs if infra(r)]
    if not bad:
        continue
    with path.with_suffix(".infra-errors.jsonl").open("a") as f:
        f.writelines(json.dumps(r) + "\n" for r in bad)
    path.write_text("".join(json.dumps(r) + "\n" for r in recs if not infra(r)))
    print(f"{path}: moved {len(bad)} of {len(recs)}")
