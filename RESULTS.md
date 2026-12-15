# Results

The raw results of the reproduction that the posts quote are published as a release of this
repository, so you can check every figure against the records behind it and set your own run beside
ours. They are not in git (`results/` and `overhead/prod/out/` are ignored).

| Set | Release | What it holds |
|---|---|---|
| Reproduction, November 18–19, 2026 | `reproduction-2.588.1` | `reproduction-results.tar.zst.part-*`: the cost study re-run with Agent Mesh release 2.588.1 from portal downloads and Deep Agents 0.7.34, every arm straight to the Anthropic API (`results/repro-*`), the set-aside runs (`invalid-*`, `native-repro-*`), and the runtime study re-run on one c7g.4xlarge (`overhead/prod/out/aws-2588`). `followup-reruns.tar.zst`: the four follow-up runs in REPRODUCTION.md (`results/rerunA-*`, `rerunB-uploads`, `rerunC-*`, `overhead/prod/out/aws-da-packages`). |

The posts quote this set, with file uploads from the ten-session run (`rerunB-uploads`) and the
runtime figures from `aws-2588`.

Not published as raw data: the original runs of November 4–11 (an Agent Mesh main-branch build
through an internal LLM proxy, and the Google ADK and Microsoft Agent Framework runs), and the
GPT-6 and Gemini runs in [MODELS.md](MODELS.md). Their figures are in REPRODUCTION.md and
MODELS.md, and the scripts here re-run them.

In the published archives, local paths, the benchmark machine's host name and user names in the logs are
replaced with placeholders (`<repo>`, `~`, `bench-host`, `bench`), and the ticket text in the ticket-routing
records is removed, because it comes from the Bitext dataset, which has its own licence (CDLA-Sharing-1.0) and is
not redistributed here; `triage/gen.py` rebuilds the tickets from it. Every measured value is unchanged. The
proxy logs of the two set-aside `invalid-no-api-tools` runs are left out, because they listed files on the
benchmark machine, so the accounting gate reports `NO PROXY LOG` for those records.

## Fetch

From the repository root:

```bash
gh release download reproduction-2.588.1 --repo SolaceLabs/agent-mesh-benchmarks --dir /tmp/repro
(cd /tmp/repro && sha256sum -c SHA256SUMS)
cat /tmp/repro/reproduction-results.tar.zst.part-* | zstd -d | tar -xf -   # -> results/, overhead/prod/out/
zstd -dc /tmp/repro/followup-reruns.tar.zst | tar -xf -
```

The set lands in `results/` and `overhead/prod/out/`, the scripts' defaults. If you also run the
benchmarks yourself, fetch the published set into a separate checkout or move it aside first, since
`scripts/reproduce_cost.sh` writes to the same folders.

## Every figure in the posts

```bash
python -m analysis.cost_post_figures --set reproduced                          # what the cost post quotes
python -m analysis.runtime_post_figures --dir overhead/prod/out/aws-2588 --tag=-aws-2588
python -m analysis.gate_all results/repro-* results/rerun*                     # the accounting gate
python -m analysis.triage_cost                                                 # ticket routing, decision node priced as billed
```

`analysis.repro_compare`, `analysis.repro_decompose`, `cost_post_figures --set published` and
`analysis.fw_compare analysis/fw-spec-reproduced.json` (the five-framework table) also read the
original runs' records, which are not published.

## Comparing your run with ours

`scripts/reproduce_cost.sh` writes the same `results/repro-*` folders as the published set, so
`python -m analysis.cost_post_figures --set reproduced --base <your results>` prints your figures in
the same form as ours; your file uploads come from the three-session `repro-uploadsession`, where
ours come from the ten-session follow-up. Set the two side by side and note each row whose ratio
differs by more than its run-to-run spread (REPRODUCTION.md gives ours).

## Adding a later run

Keep each set whole. Publish a new run's `results/` and `overhead/prod/out/` folders as a new
release (`gh release create <tag> --notes ...` with the archives split under 2 GB and a
`SHA256SUMS`), never by replacing an asset of an earlier release. Then add the run as an entry in
`SETS` in `analysis/cost_post_figures.py` (one path pair per family), run it next to the others,
and use `analysis/repro_decompose.py` to see which side's calls and tokens moved.
