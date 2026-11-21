# Result sets

Two sets of raw results back the posts. Both are kept unchanged as release assets of this
repository, so a later run can be set against either one. Neither is in git (`results/` and
`overhead/prod/out/` are ignored).

| Set | Release | What it holds |
|---|---|---|
| Original runs, November 4–11, 2026 | `published-runs-2026-11` | `results.tar.zst.part-*`: every cost-study record as first published (Agent Mesh main-branch build of November 4, Deep Agents 0.7.32 and 0.7.34, Agent Mesh and Deep Agents through an internal LLM proxy, Google ADK and Microsoft Agent Framework straight to the API). `overhead-prod-out.tar.zst.part-*`: the runtime study's duration rows from November 10–11. |
| Reproduction, November 18–19, 2026 | `reproduction-2.588.1` | `reproduction-results.tar.zst.part-*`: the cost study re-run with Agent Mesh release 2.588.1 from portal downloads and Deep Agents 0.7.34, every arm straight to the Anthropic API (`results/repro-*`), the set-aside runs (`invalid-*`, `native-repro-*`), and the runtime study re-run on one c7g.4xlarge (`overhead/prod/out/aws-2588`). `followup-reruns.tar.zst`: the four follow-up runs in REPRODUCTION.md (`results/rerunA-*`, `rerunB-uploads`, `rerunC-*`, `overhead/prod/out/aws-da-packages`). |

A third set, `model-families-2026-11-19`, holds the same workloads on GPT-6 Sol, GPT-6 Luna and Gemini 4 Neon
(`model-families-results.tar.zst`); [MODELS.md](MODELS.md) describes it.

In the published archives, local paths, the benchmark machine's host name and user names in the logs are
replaced with placeholders (`<repo>`, `~`, `bench-host`, `bench`); every measured value is unchanged. The
proxy logs of the two set-aside `invalid-no-api-tools` runs are left out, because they listed files on the
benchmark machine, so the accounting gate reports `NO PROXY LOG` for those records.

The posts now quote the reproduction, with file uploads from the ten-session run (`rerunB-uploads`)
and the runtime figures from `aws-2588`. Google ADK and Microsoft Agent Framework ran straight to the
API in the original runs and were not re-run; their records come from the original set.

## Fetch

From the repository root:

```bash
mkdir -p original && (cd original &&
  gh release download published-runs-2026-11 --repo SolaceLabs/agent-mesh-benchmarks &&
  sha256sum -c SHA256SUMS &&
  cat results.tar.zst.part-* | zstd -d | tar -xf - &&           # -> original/results/
  cat overhead-prod-out.tar.zst.part-* | zstd -d | tar -xf -)   # -> original/overhead/prod/out/

gh release download reproduction-2.588.1 --repo SolaceLabs/agent-mesh-benchmarks --dir /tmp/repro
(cd /tmp/repro && sha256sum -c SHA256SUMS)
cat /tmp/repro/reproduction-results.tar.zst.part-* | zstd -d | tar -xf -   # -> results/, overhead/prod/out/
zstd -dc /tmp/repro/followup-reruns.tar.zst | tar -xf -
```

The reproduction lands in `results/` and `overhead/prod/out/` (the scripts' defaults) and the
original set in `original/`; both are git-ignored.

## Every figure in the posts

```bash
python -m analysis.cost_post_figures --set reproduced                          # what the cost post quotes
python -m analysis.cost_post_figures --set published --base original/results   # the same figures from the original runs
python -m analysis.repro_compare --published original/results                  # every cost row, side by side
python -m analysis.fw_compare analysis/fw-spec-reproduced.json                 # the five-framework table
python -m analysis.runtime_post_figures --dir overhead/prod/out/aws-2588 --tag=-aws-2588
python -m analysis.gate_all results/repro-* results/rerun*                     # the accounting gate
```

`cost_post_figures --set published` reproduces every figure of the post as first published, which
checks the script; `--set reproduced` gives the figures the post quotes now.
`analysis/fw-spec-reproduced.json` sets the reproduced Agent Mesh and Deep Agents records against the
original Google ADK and Microsoft Agent Framework ones (`original/results/fw1110-*`).

## Adding a later run

Keep each set whole. Publish a new run's `results/` and `overhead/prod/out/` folders as a new
release (`gh release create <tag> --notes ...` with the archives split under 2 GB and a
`SHA256SUMS`), never by replacing an asset of an earlier release. Then add the run as a third entry
in `SETS` in `analysis/cost_post_figures.py` (one path pair per family), run it next to the other two,
and use `analysis/repro_decompose.py` to see which side's calls and tokens moved.
