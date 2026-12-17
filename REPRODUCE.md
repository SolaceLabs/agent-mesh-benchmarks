# Independent reproduction checklist

For a reviewer re-running the benchmarks from scratch, with nothing but this repository, API keys and
Agent Mesh. Work on a machine that did not run the original benchmarks, and record every deviation.

Choose how you get Agent Mesh before you start:

| Route | Version | Login | Use it to |
|---|---|---|---|
| Solace Product Portal | 2.588.1, the version of the published reproduction | Yes | check the published numbers |
| Public source | v2.617.0 or a later tag | No | run the same comparison on a later version |

2.588.1 is not available as public source, so a source build is a deviation to record. Each route has
its own licence terms; read them before you run a comparison.

## Before you start

- [ ] Docker is running and reports the architecture you will download or build for (`docker info --format '{{.Architecture}}'`).
- [ ] At least 40 GB of free disk (the STR image is about 8 GB once loaded; a source
      build adds about 15 GB of build cache, which `docker builder prune` frees afterwards).
- [ ] Docker runs without Kubernetes (no k3s in Colima, Kubernetes off in Docker Desktop). Kubernetes'
      image garbage collection deletes images no running container uses, and the benchmark image sits
      unused between stacks; a deleted image shows as `timed out waiting for .../api/v1/version` and
      `Unable to find image 'agent-mesh-bench-sam:...'` in `sam-*.log`. On Colima, a profile without
      Kubernetes works: `colima start bench --cpu 12 --memory 16`, then `DOCKER_CONTEXT=colima-bench`.
- [ ] Python 3.12 and `uv` are installed; `uv sync` succeeds.
- [ ] An Anthropic API key with enough rate limit for three parallel lanes, in a file
      `ANTHROPIC_API_KEY=...`, and an OpenRouter key in a file `OPENROUTER_API_KEY=...`.
- [ ] Portal route: from the portal release, the Linux CLI archive (`CLI/`) and the STR image archive
      (`Images/<arch>/`); for the runtime study also the Agent Mesh image archive.
      `scripts/portal_setup.sh` checks the arm64 CLI and STR archives of release 2.588.1 against
      `scripts/portal-archives.sha256`. Check any other archive against `file_checksum` in the
      release's `solace-agent-mesh-<version>-bom.yaml`.

## Setup

- [ ] Portal route: `bash scripts/portal_setup.sh --cli ... --str-image ...` ends with `wrote .portal.env`.
- [ ] Source route: `bash scripts/source_setup.sh` ends with `wrote .portal.env`. Record the commit it prints.
- [ ] `uv run --with aiohttp==3.14.5 python -m scripts.setup_smoke` prints `OK` (a simulated model, no API key).
- [ ] `.venv/bin/python dabstep/fetch.py && .venv/bin/python dabstep/sample.py && .venv/bin/python deliverables/gen.py`.
- [ ] For ticket routing, download `Bitext_Sample_Customer_Support_Training_Dataset_27K_responses-v11.csv` from the
      [Bitext customer-support dataset](https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset)
      (CDLA-Sharing-1.0), then `.venv/bin/python -m triage.gen <path to the csv>` writes `data/triage/tasks.jsonl`.
- [ ] `.venv/bin/python -m pytest -q tests` passes (graders, pricing, proxy parsing).

## Smoke run (about $2)

```bash
ANTHROPIC_ENV=... . scripts/release_env.sh
export BENCH_CLIENT_SURFACE=ui
OUT_NAME=smoke DATASETS=deliverables ARMS="sam-2588 da-stock" bash scripts/run_arms.sh pilot claude-sonnet-5-5 1
```

`BENCH_CLIENT_SURFACE=ui` makes the client declare a web UI, as the Agent Mesh web UI does and as
`scripts/reproduce_cost.sh` sets for every run. Agent Mesh offers its model table rendering only to
a client that declares a UI; without it the client counts as an API caller, the model types each
table as Deep Agents' does, and the table results do not reproduce.

- [ ] Both arms finish all 10 tasks; `results/smoke/claude-sonnet-5-5/sam-sam-2588.log` has no
      `toolset tools not registered` line.
- [ ] `.venv/bin/python -m analysis.tap_check results/smoke/claude-sonnet-5-5/<arm>.jsonl results/smoke/claude-sonnet-5-5/tap-<arm>.jsonl`
      prints `ACCOUNTING GATE: PASS` for both arms.
- [ ] Every request in the tap logs has `"autoCacheEmulated": false` and goes to `https://api.anthropic.com`.

## Full cost run (about $250, several hours)

- [ ] `ANTHROPIC_ENV=... OPENROUTER_ENV=... bash scripts/reproduce_cost.sh` finishes all three lanes
      (`results/repro-lane-*.log` end without a traceback).
- [ ] The accounting gate passes for every arm of every family.
- [ ] `.venv/bin/python -m analysis.cost_post_figures --set reproduced` produced; set it beside the
      published set (RESULTS.md) and note each row whose ratio differs by more than its run-to-run spread.

## Runtime run (about $3 of AWS or one 16-core Linux host, about 5 hours)

- [ ] `overhead/prod/sam-image/sam.sha` names the version. `overhead/prod/sam-image/extract_sam.sh <app image archive>`
      writes it on the portal route, and `scripts/source_setup.sh` on the source route.
- [ ] `overhead/prod/aws/run_all.sh` finishes all five frameworks; no row has `hostLoad1m` above 20
      or a non-zero `sessionErrors`.
- [ ] `overhead/prod/aws/teardown.sh` reports the instance terminated, the security group and key pair deleted.

## Report

Send the `repro_compare` table, the runtime table from `analysis.overhead_curve`, the deviations you
recorded, and anything you could not run from this repository alone.
