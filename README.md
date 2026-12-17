# Agent Mesh benchmarks

The harness, data generators, graders and analysis behind two posts about Solace Agent Mesh:

- **Same Model, a Fraction of the Bill**: model cost and accuracy of Agent Mesh against LangChain
  Deep Agents (plus Google ADK and Microsoft Agent Framework) on the same tasks, the same model and
  the same instructions.
- **Serve More AI Agent Traffic per CPU Core**: throughput, CPU, latency and memory of Agent Mesh,
  Deep Agents, Google ADK, Microsoft Agent Framework and Strands Agents on equal 4-core containers
  with a simulated model.

Everything needed to re-run both is here. The raw results of the reproduction on release 2.588.1,
which the posts quote, are a release of this repository; [RESULTS.md](RESULTS.md) says how to fetch
them and which script prints every figure the posts quote.

## What is measured, and how

**Cost study.** Each workload family is a generator with a fixed seed (`*/gen.py`), a grader, and one
runner per framework. Every model request goes through a small recording proxy
(`common/anthropic_tap.py`) that forwards to the Anthropic API unchanged and logs the provider's own
usage block, so cost comes from the provider's token counts priced at Anthropic list prices
(`common/pricing.py`). The accounting gate (`analysis/tap_check.py`) checks each run's recorded
cost against the proxy log.

Fairness rules, the same on every side:

- Same model, recorded per attempt from the provider response. Neither side sends a temperature or a
  thinking setting; both send `max_tokens` 128,000.
- The same model-call budget per task, the same task text, one grader for all.
- Errors and budget hits stay in the denominator. An Agent Mesh run whose log shows a tool set failing
  to register is discarded, never averaged.
- Each framework as installed: Deep Agents without ripgrep (its documented fallback search),
  Agent Mesh with its default context settings.

**Runtime study** (`overhead/prod/`). Each framework's application runs in a container capped at
4 cores and 8 GB, with its own database or session store outside the cap; Agent Mesh runs on a
Solace event broker. A simulated Anthropic model (`overhead/mock_anthropic.py`) answers every
framework with the same timing. Simulated users hold five-turn conversations back to back; CPU comes
from each container's cgroup counters (`overhead/prod/cgmon.py`). Every run gets a fresh database and
application container.

## Layout

```
arms/            one runner per framework: sam (Agent Mesh), da (Deep Agents), adk, maf, pipeline (LangGraph)
common/          pricing, the recording proxy, records
<family>/        generator and grader per workload: deliverables (tables), dabstep, longsession, logsession,
                 uploadsession, apisession, overflow (incident), hopsession (delegation), manytools, feed
                 (monitor), triage (ticket routing)
analysis/        figures and comparisons; cost_post_figures.py prints every cost figure of the post
scripts/         runners per family; reproduce_cost.sh re-runs every published cost row
overhead/prod/   the runtime harness: compose.yaml, run.py, per-framework servers, aws/ (provision, run, teardown)
```

## Reproduce the cost study

Requirements: macOS or Linux with Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), an
Anthropic API key, an OpenRouter key for the two decision-node arms, and Agent Mesh, either release
2.588.1 from the [Solace Product Portal](https://products.solace.com/) (login required) or a build of
its [public source](https://github.com/SolaceProducts/solace-agent-mesh) (no login).

Run the families through `scripts/reproduce_cost.sh`, or source `scripts/release_env.sh` before running a
single family's `scripts/run_*.sh`: without it, those scripts look for the pre-release builds of the
original runs (`bin/sam-main1104` and similar), which are not distributed.

1. Environment and data:

   ```bash
   uv sync
   .venv/bin/python dabstep/fetch.py && .venv/bin/python dabstep/sample.py
   .venv/bin/python deliverables/gen.py
   .venv/bin/python -m triage.gen <Bitext csv>   # ticket routing; see REPRODUCE.md for the download
   # the other families' data is committed under data/
   ```

2. Agent Mesh, by one of two routes. Each comes with its own licence terms; read them before you run
   a comparison.

   **Release 2.588.1 from the Solace Product Portal**, the version behind the reproduction results.
   From the release (Products, then Agent_Mesh, then the release), download for the architecture your
   Docker runs (`arm64` on Apple silicon, `amd64` on most other machines):

   - `CLI/solace-agent-mesh-<version>-cli-linux-<arch>.tar.gz`, the `sam` binary;
   - from `Images/<arch>/`, the Secure Tool Runtime image archive (`solace-agent-mesh-str`), which
     carries the tools, including the Python sandbox behind `execute_python_code`;
   - for the runtime study only, the Agent Mesh image archive (`solace-agent-mesh`) from the same folder.

   Then build the container every Agent Mesh arm runs in (`arms/sam/container`: the STR image plus
   the CLI's `sam` and the Python packages the benchmark's MCP servers need):

   ```bash
   bash scripts/portal_setup.sh --cli <cli archive> --str-image <STR image archive> [--app-image <app image archive>]
   ```

   **The public source**, with no login. This builds the same container, and the binary for the
   runtime study, from a tag of the source repository. The build took 26 minutes on a GitHub-hosted
   runner:

   ```bash
   bash scripts/source_setup.sh                    # v2.617.0, or another tag with --ref
   uv run --with aiohttp==3.14.5 python -m scripts.setup_smoke   # optional check, no API key
   ```

   The source is public from v2.617.0 on, so this route measures a later version than 2.588.1, and
   its costs and throughput can differ from [RESULTS.md](RESULTS.md). Say which version you ran when
   you report results. The result files are named `sam-2588` on either route, because the analysis
   scripts look for that name.

   Agent Mesh runs in the container; Deep Agents and the other frameworks run on the host. The
   container reaches the recording proxy through Docker's host gateway, and the repository is
   mounted at the same path inside it.

3. Keys, each in a file holding one `NAME=value` line, never on the command line:
   `ANTHROPIC_ENV` (`ANTHROPIC_API_KEY`) and `OPENROUTER_ENV` (`OPENROUTER_API_KEY`).

4. Run and compare:

   ```bash
   ANTHROPIC_ENV=... OPENROUTER_ENV=... bash scripts/reproduce_cost.sh
   .venv/bin/python -m analysis.cost_post_figures --set reproduced   # compare with RESULTS.md
   ```

   `reproduce_cost.sh` runs three lanes side by side (`runs`, `sessions`, `others`) and can run one
   lane alone. Records are appended and resumable.

## Reproduce the runtime study

```bash
overhead/prod/sam-image/extract_sam.sh <app image archive>               # portal route only; source_setup.sh already put the binary there
STATE_DIR=~/bench-aws overhead/prod/aws/provision.sh                     # one c7g.4xlarge, SSH from your IP only
# copy the repository to ~/bench on the server, then on the server:
TAG=-aws-2588 bash overhead/prod/aws/run_all.sh                          # about 5 hours
# meanwhile, on your machine: copies results back every 10 minutes, tears the server down at the end
STATE_DIR=~/bench-aws TAG=-aws-2588 overhead/prod/aws/watch.sh overhead/prod/out/aws-2588
python -m analysis.overhead_curve --dir overhead/prod/out --tags sam=-aws-2588,da=-aws-2588,adk=-aws-2588,maf=-aws-2588,strands=-aws-2588
```

The server powers itself off, which terminates it, after MAX_HOURS (six by default; the five-framework run takes about five). Any 16-core Linux host with
Docker (cgroupfs driver) works; the AWS scripts are one way to get an identical one.

## How the published runs differ from a re-run on a release

- The original Agent Mesh and Deep Agents cost runs went through an internal LLM proxy, with the
  recording proxy re-applying Deep Agents' cache marks the proxy dropped; Google ADK and Microsoft
  Agent Framework went straight to the Anthropic API. `reproduce_cost.sh` sends every arm straight
  to the API.
- The original Agent Mesh cost runs used a build of the main branch from November 4, 2026 and the
  runtime runs a build of a fix that shipped in release 2.588.1; the re-run uses release 2.588.1.
- The original Deep Agents runs used 0.7.32 for tables, teams, the monitor, 80 tools and ticket
  routing, and 0.7.34 for the rest; the re-run uses 0.7.34 throughout.

## Data

- DABstep, a benchmark from Adyen and Hugging Face (`adyen/DABstep` on Hugging Face), is downloaded
  by `dabstep/fetch.py`; its answer key is built locally from leaderboard answers scored correct and
  is not redistributed. The official scorer is vendored in `dabstep/vendor/` (see its README).
- Ticket routing samples the Bitext customer-support dataset, which you download yourself;
  `triage/gen.py` builds the sample from it (see REPRODUCE.md).
- `sectest/` is a defensive prompt-injection experiment against stub tools, so `data/sectest/`
  deliberately contains injection text aimed at `.example` addresses.
- Every other dataset is synthetic, generated with the recorded seed.

## License

Copyright 2026 Solace Corporation. Licensed under the Apache License 2.0; see [LICENSE](LICENSE) and
[NOTICE](NOTICE). The vendored DABstep files in `dabstep/vendor/` are under Creative Commons
Attribution 4.0, as described in `dabstep/vendor/README.md`, and `dabstep/prompt.py` adapts one of their prompts. Datasets the scripts download (DABstep,
the Bitext customer-support dataset under CDLA-Sharing-1.0) keep their own licences and are not
redistributed here.

The licences of the Python packages the harness and the runtime study's images install are listed in [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md).
See [CONTRIBUTING.md](CONTRIBUTING.md) to contribute and [SECURITY.md](SECURITY.md) to report a vulnerability.
