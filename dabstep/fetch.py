"""Download DABstep's context files and tasks, and build a local answer key.

The 450 `default` tasks ship without answers; the leaderboard grades them. The
dataset also publishes `task_scores`: every submission's answer per task with the
leaderboard's verdict. An answer the leaderboard scored True is the ground truth,
so we take those, check that all True answers for a task agree under the official
scorer, and drop tasks no submission ever solved (they cannot be graded locally).

Agents never see this data: neither arm has web access.
"""

import io
import json
import pathlib
import sys
import time
import urllib.request

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).parent / "vendor"))
from scorer import question_scorer  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent / "data" / "dabstep"
HF = "https://huggingface.co"
CONTEXT_FILES = ["payments.csv", "fees.json", "manual.md", "payments-readme.md",
                 "merchant_data.json", "merchant_category_codes.csv", "acquirer_countries.csv"]


def get(url: str, attempts: int = 6) -> bytes:
    for i in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=300) as r:
                return r.read()
        except Exception as e:  # HF parquet export is sometimes "busier than usual"
            if i == attempts - 1:
                raise
            print(f"retry {url}: {e}", file=sys.stderr)
            time.sleep(10 * (i + 1))
    raise AssertionError


def parquet_urls(config: str) -> dict:
    for i in range(10):
        d = json.loads(get(f"{HF}/api/datasets/adyen/DABstep/parquet/{config}"))
        if "error" not in d:
            return d
        time.sleep(15)
    raise RuntimeError(f"parquet export for {config} unavailable")


def fetch_context() -> None:
    ctx = ROOT / "context"
    ctx.mkdir(parents=True, exist_ok=True)
    for name in CONTEXT_FILES:
        dest = ctx / name
        if not dest.exists():
            dest.write_bytes(get(f"{HF}/datasets/adyen/DABstep/resolve/main/data/context/{name}"))
        print(f"{name}: {dest.stat().st_size} bytes")


def fetch_tasks() -> pd.DataFrame:
    frames = []
    for split, urls in parquet_urls("tasks").items():
        for u in urls:
            df = pd.read_parquet(io.BytesIO(get(u)))
            df["split"] = split
            frames.append(df)
    tasks = pd.concat(frames, ignore_index=True)
    tasks.to_json(ROOT / "tasks.jsonl", orient="records", lines=True)
    return tasks


def fetch_task_scores() -> pathlib.Path:
    """The `task_scores` config has no parquet export, so pull its raw JSONL files."""
    from huggingface_hub import snapshot_download

    snapshot_download("adyen/DABstep", repo_type="dataset", allow_patterns=["data/task_scores/*"],
                      local_dir=str(ROOT / "hf"), max_workers=16)
    return ROOT / "hf" / "data" / "task_scores"


def load_task_scores(directory: pathlib.Path) -> pd.DataFrame:
    rows = []
    for path in sorted(directory.glob("*.jsonl")):
        with path.open() as f:
            for line in f:
                line = line.strip()
                if line:
                    rec = json.loads(line)
                    rows.append({"submission_id": path.stem, "task_id": str(rec.get("task_id")),
                                 "score": rec.get("score"), "agent_answer": rec.get("agent_answer")})
    return pd.DataFrame(rows)


def build_answer_key(tasks: pd.DataFrame) -> dict:
    scores = load_task_scores(fetch_task_scores())
    correct = scores[scores["score"].astype(str).str.lower() == "true"]

    key = {}
    for row in tasks[tasks["split"] == "dev"].itertuples():
        key[str(row.task_id)] = {"answer": row.answer, "source": "dev_split", "n_correct": None}
    for task_id, group in correct.groupby("task_id"):
        if task_id in key:
            continue
        answers = group["agent_answer"].astype(str).tolist()
        reference = group["agent_answer"].astype(str).mode().iloc[0]
        agreeing = sum(question_scorer(a, reference) for a in answers)
        key[task_id] = {"answer": reference, "source": "task_scores", "n_correct": len(answers),
                        "agreement": round(agreeing / len(answers), 4)}
    (ROOT / "answer_key.json").write_text(json.dumps(key, indent=1, sort_keys=True))
    return key


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    fetch_context()
    tasks = fetch_tasks()
    key = build_answer_key(tasks)
    default = tasks[tasks["split"] == "default"]
    keyed = default[default["task_id"].astype(str).isin(key)]
    print(f"tasks: {len(default)} default ({(default['level'] == 'hard').sum()} hard), "
          f"{(tasks['split'] == 'dev').sum()} dev")
    print(f"answer key: {len(keyed)} of {len(default)} default tasks gradable "
          f"({(keyed['level'] == 'hard').sum()} hard)")
    low = {k: v for k, v in key.items() if v.get("agreement", 1) < 1}
    print(f"tasks whose correct answers disagree under the scorer: {len(low)}")


if __name__ == "__main__":
    main()
