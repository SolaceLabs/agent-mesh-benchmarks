"""Pick the DABstep Hard tasks the study runs, with a fixed seed.

A task is eligible when its answer key is trustworthy: at least MIN_CORRECT
leaderboard submissions were scored correct on it, and every one of those answers
agrees with the key under the official scorer. The pilot set is drawn from the
full sample so pilot numbers are a subset of the headline run.
"""

import json
import pathlib

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent / "data" / "dabstep"
SEED = 20261029
SAMPLE_SIZE = 100
PILOT_SIZE = 10
MIN_CORRECT = 3


def main() -> None:
    key = json.loads((ROOT / "answer_key.json").read_text())
    tasks = pd.read_json(ROOT / "tasks.jsonl", lines=True, dtype={"task_id": str})
    hard = tasks[(tasks["split"] == "default") & (tasks["level"] == "hard")].copy()
    hard["n_correct"] = hard["task_id"].map(lambda t: key[t].get("n_correct") or 0)
    hard["agreement"] = hard["task_id"].map(lambda t: key[t].get("agreement", 1.0))

    print("hard tasks:", len(hard))
    print("n_correct quantiles:", hard["n_correct"].quantile([0, 0.1, 0.25, 0.5, 0.9]).to_dict())
    disagreeing = hard[hard["agreement"] < 1]
    print("answer-key disagreements:", disagreeing[["task_id", "n_correct", "agreement"]].to_dict("records"))

    eligible = hard[(hard["n_correct"] >= MIN_CORRECT) & (hard["agreement"] == 1)]
    print(f"eligible: {len(eligible)} (n_correct >= {MIN_CORRECT}, full agreement)")

    sample = eligible.sample(n=SAMPLE_SIZE, random_state=SEED)
    pilot = sample.sample(n=PILOT_SIZE, random_state=SEED)
    for name, df in (("sample", sample), ("pilot", pilot)):
        out = df[["task_id", "question", "guidelines", "level"]].copy()
        out["answer"] = out["task_id"].map(lambda t: key[t]["answer"])
        out.to_json(ROOT / f"{name}.jsonl", orient="records", lines=True)
        print(f"wrote {name}.jsonl: {len(out)} tasks")


if __name__ == "__main__":
    main()
