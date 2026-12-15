# Reproduction of the cost study, November 18–19, 2026

Every published cost row of *Same Model, a Fraction of the Bill*, re-run with this repository:

- Agent Mesh **release 2.588.1**, from Solace Product Portal downloads only: the Linux CLI's `sam`
  in a container built from the release's STR image (`scripts/portal_setup.sh`), so the tools and the
  Python sandbox are the shipped ones.
- LangChain **Deep Agents 0.7.34** with its pinned LangChain stack (`uv.lock`), as installed, without ripgrep.
- Every arm **straight to the Anthropic API** (`scripts/release_env.sh`), with the published task
  sets, seeds, repetitions and arms (`scripts/reproduce_cost.sh`).

```bash
python -m analysis.repro_compare --published <original results>    # the table below (original records: not published)
python -m analysis.gate_all results/repro-*                          # the accounting gate, every arm
```

## What differs from the published runs

- The published Agent Mesh and Deep Agents runs went through an LLM proxy: a LiteLLM
  proxy in front of Amazon Bedrock, so Claude was served by Bedrock rather than by Anthropic's API.
  The recording proxy re-applied Deep Agents' cache marks on that route. Google ADK and Microsoft
  Agent Framework went straight to the API. Here every arm goes straight to the API. Two results
  change with the route: DABstep (Deep Agents thinks more through the proxy, see A below) and 80
  tools with skills (see the note under "Changed").
- The published Agent Mesh runs used a build of the main branch (November 4); here release 2.588.1.
- The published Deep Agents runs used 0.7.32 for tables, teams, the monitor, 80 tools and ticket
  routing; here 0.7.34 throughout.

## Results

Agent Mesh's mean cost per run as a multiple of Deep Agents' (below 1.0, Agent Mesh is cheaper), and
each side's pass rate. n is runs; DABstep is one pass for Agent Mesh and three for Deep Agents, as published.

| Row | Model | Published | Reproduced | Pass rate, reproduced (AM / DA) |
|---|---|---:|---:|---|
| Tables, 28 tasks | Sonnet | 0.19× | 0.20× | 100% / 100% |
| DABstep, 100 hard | Sonnet | 0.85× | **1.08×** | 60% / 58% |
| DABstep pilot | Haiku | 1.10× | 1.28× | 37% / 33% |
| 40-turn sessions, smaller tables | Sonnet | 0.49× | 0.49× | 100% / 67% |
| 40-turn sessions, wide tables | Sonnet | 0.17× | 0.18× | 67% / 67% |
| 40-turn sessions | Haiku | 0.15× | 0.16× | 100% / 50% |
| 18-turn log investigation | Sonnet | 0.29× | 0.32× | 100% / 100% |
| 18-turn log investigation | Haiku | 0.08× | 0.10× | 100% / 100% |
| 15-turn file uploads | Sonnet | 0.86× | **1.07×** | 100% / 100% |
| 15-turn file uploads | Haiku | 0.14× | **0.89×** | 100% / 67% |
| 46-turn incident | Sonnet | 0.21× | 0.24× | 100% / 100% |
| 46-turn incident | Haiku | 0.24× | 0.31× | 100% / 100% |
| 20-turn orders API | Sonnet | 0.51× | 0.61× | 100% / 100% |
| Teams of agents, orchestrator and specialist | Sonnet | 0.32× | 0.34× | 100% / 100% |
| Two-level delegation | Sonnet | 0.48× | 0.52× | 100% / 100% |
| 80 tools | Sonnet | 1.22× | **1.41×** | 96% / 100% |
| 80 tools | Haiku | 1.24× | 1.37× | 96% / 100% |
| 80 tools, skills on both | Sonnet | 0.98× | 0.85× | 97% / 100% |
| 80 tools, skills on both | Haiku | 1.16× | 1.20× | 96% / 100% |
| Monitor, one session vs one thread | Sonnet | 0.58× | **0.88×** | 67% / 100% |
| Monitor, one session vs one thread | Haiku | 0.14× | 0.16× | 33% / 33% |
| Monitor, fresh session each hour | Sonnet | 1.29× | 1.24× | 99% / 99% |
| Monitor, fresh session each hour | Haiku | 0.58× | 0.76× | 100% / 99% |
| Monitor, workflow vs thread | Sonnet | 0.03× | 0.03× | 100% / 100% |
| Monitor, workflow vs thread | Haiku | 0.01× | 0.01× | 100% / 33% |
| Monitor, decision-node workflow vs thread | Sonnet | 0.0006× | 0.0007× | 100% / 100% |
| Monitor, LangGraph pipeline vs thread | Sonnet | 0.01× | 0.01× | 100% / 100% |
| Ticket routing, decision node alone vs Deep Agents | Sonnet | 0.015× | 0.015× | 93% / 99% |
| Ticket routing, decision node escalating to an agent vs Deep Agents | Sonnet | 0.36× | 0.27× | 98% / 99% |
| Ticket routing, agent vs Deep Agents | Sonnet | 1.72× | 1.25× | 98% / 99% |

Decision-node rows price each call to the Jev decision model at what OpenRouter billed: $0.0028 for
122 decisions, about $0.000023 each. Agent Mesh's token ledger, which the records' `costUsd` comes
from, prices those calls at the chat model's rates, about 90 times too high; earlier versions of this
table used it and showed ticket routing with a decision node at 1.43×. `analysis.repro_compare`
reprices decision-only records, and `python -m analysis.triage_cost` reprices the escalating arm,
whose Claude calls it takes from the recording proxy's log.

**Holds:** tables, the 40-turn sessions, logs, the incident, the orders API, delegation, the
workflow and decision-node monitors, and ticket routing with a decision node; most within a few
hundredths, all on the same side of 1.0.

**Changed (bold above):**

- *Uploads, Haiku* 0.14× → 0.89×. The published ratio rests on one Deep Agents run that cost $0.33
  against $0.02–0.04 for the other two; without it the two are about even, as here.
- *Uploads, Sonnet* 0.86× → 1.07×: three runs each, within run-to-run spread, now on the other side of even.
- *DABstep* 0.85× → 1.08×. Agent Mesh's cost per question is unchanged ($0.080 → $0.084); Deep
  Agents' fell 18% ($0.094 → $0.078) straight to the API. Medians are $0.052 against $0.049: about even.
- *80 tools* 1.22× → 1.41× (Sonnet): a larger loss for Agent Mesh with 80 tools loaded. With skills on
  both sides it is 0.85× (was 0.98×). That row depends on call timing. Through the proxy, calls took
  about three times as long (6.4 s against 2.3 s for Agent Mesh on Sonnet), and Agent Mesh's
  skills arm wrote its prompt to the cache far more often: 0.19 cache writes per cache read against
  0.07 straight to the API on Sonnet, 0.18 against 0.10 on Haiku, while Deep Agents' barely moved
  (0.24 against 0.19, 0.22 against 0.22). Cached prompts expiring between slow calls is the likely
  cause; these runs do not prove it.
- *Monitor, one session* 0.58× → 0.88× (Sonnet).

## Why the changed rows moved

`python -m analysis.repro_decompose --published <original results>` (original records: not published) splits each changed row into
each side's calls and tokens. Two effects explain most of it.

- **Agent Mesh 2.588.1 sends four more tools on every call** than the November 4 build:
  `load_skill`, `unload_skill`, `sub_task` and `_notify_artifact_save` (skills and sub-tasks are on by
  default). Requests grew 6 to 11 KB for the same work, and cache reads per call rose 11% (DABstep) to
  42% (the hourly monitor) at the same number of calls: Agent Mesh costs 5–23% more on DABstep, 80
  tools, uploads and the orders API. This is what the release ships, not a measurement difference.
- **Deep Agents thinks less straight to the API** than through the internal proxy the published runs
  used: with the same version, tools and settings (no thinking setting sent, so the model decides),
  thinking tokens per call fell from 346 to 186 on DABstep and from 462 to 304 on the monitor, with
  fewer calls and less output; its DABstep cost fell 18%. The proxy's responses also lack the usage
  fields the API returns (`inference_geo`, `speed`). Whether the route or the date causes the
  difference is not settled by these runs.

Row by row:

- *DABstep*: 1.08×, 95% CI 0.98–1.19, Agent Mesh cheaper on 51 of 100 questions (published 0.85×,
  0.78–0.92, 68 of 100). Agent Mesh +5%, Deep Agents −18%.
- *Uploads, Haiku*: the published Deep Agents run that cost $0.33 grew its prompt to 161,000 tokens,
  12 turns over 100,000, where Haiku's price per token is higher; Deep Agents summarizes only at 85%
  of the window. No reproduced run passed 100,000 (peak 80,000). Real behaviour, but how often it
  happens is not known from three runs.
- *Monitor, one session, Sonnet*: Agent Mesh's cache writes match the published run for seven
  heartbeats, then rise from 5–9k to 12–19k per heartbeat: the cached prefix stops being reused
  mid-session on 2.588.1. Follow-up C below explains it: not a caching defect.
- *80 tools*: Agent Mesh +12% from the added tools; Deep Agents unchanged.
- *Ticket routing, agent*: Agent Mesh −27% (a smaller prompt on 2.588.1); Deep Agents unchanged.

## Follow-up reruns (November 19)

Four targeted reruns settled the open questions above (records in `results/rerunA-*`, `rerunB-*`,
`rerunC-*` and `overhead/prod/out/aws-da-packages`; every arm passes the accounting gate).

**A. The route, DABstep 100 Hard, one pass per arm, the same day, straight to the API and through
the internal proxy the published runs used.**

| Route | Agent Mesh $/question, thinking/call | Deep Agents $/question, thinking/call | Agent Mesh / Deep Agents (95% CI) |
|---|---|---|---|
| Internal proxy | $0.0840, 342 | $0.0910, 346 | 0.92× (0.82–1.03) |
| Straight to the API | $0.0849, 327 | $0.0766, 192 | 1.11× (0.99–1.23) |

The route does not change Agent Mesh. Through the proxy, Deep Agents thinks about 80% more per call
and costs 19% more, matching the published Deep Agents figures (346 thinking tokens per call,
$0.094 per question). The published DABstep advantage came from that route; straight to the API,
which is what a customer or a reviewer uses, the two are about even.

**B. Uploads, 10 runs per arm.** Sonnet 0.91× (95% CI 0.82–1.04, published 0.86×), Haiku 0.85×
(0.71–1.06, published 0.14×). No Deep Agents run passed 100,000 prompt tokens (0 of 10 here, 0 of 3
in the reproduction, 1 of 3 published), so the published Haiku figure was a rare run; the typical
result is close to even, slightly in Agent Mesh's favour.

**C. The monitor session, request bodies kept, on 2.588.1 and on the November 4 build.** Not a
caching defect: both builds rewrite earlier history at the same points (48 of about 100 requests,
replacing older tool results with a short placeholder), but on 2.588.1 the agent loads the saved
event lists back into the conversation with `load_artifact` (24 calls, results up to 15 KB) where
the November 4 build processed them with `execute_python_code` (26 calls, small results). The larger
history then makes each rewrite re-cache 2.5 times as much (1.22 MB against 0.48 MB over a session);
cost for the day $1.44 against $0.93. The release's larger system prompt (9.9 KB against 7.1 KB) and
tool descriptions (16.9 KB against 13.0 KB) are the likely cause of the changed strategy; which part
was not isolated.

**D. Deep Agents' runtime on its two package sets, alternated on one c7g.4xlarge** (three runs each,
all levels; `overhead/prod/aws/run_da_packages.sh`, results in `overhead/prod/out/aws-da-packages`).

| Deep Agents packages | Peak turns/s | App CPU ms/turn, 200 users | p95 at 400 users |
|---|---:|---:|---:|
| Installed November 10 (`locks/requirements-da-2026-11-10.txt`) | 79.6 | 43.1 | 14.6 s |
| Installed November 18 (`locks/requirements-da.txt`) | 106.6 | 38.0 | 4.4 s |
| Published | 78.4 | 44.0 | 14.8 s |

The November 10 packages reproduce the published Deep Agents figures; the November 18 packages give
the reproduction's. The whole runtime change is Deep Agents' own dependency releases between those
dates (the `anthropic` SDK, `langgraph-checkpoint` and its Postgres saver, `psycopg`, `httpx2`,
FastAPI), not the harness or the server. Which of them was not isolated. Against today's Deep Agents,
Agent Mesh serves 2.3× its peak turns per second, not 3.2×.

## The five-framework table against the reproduced Agent Mesh

Google ADK and Microsoft Agent Framework ran straight to the API in the published runs, so they were
not re-run; their records are set against the reproduced Agent Mesh and Deep Agents rows
(`analysis/fw-spec-reproduced.json`, `python -m analysis.fw_compare analysis/fw-spec-reproduced.json`). Cost per
task or session as a multiple of Agent Mesh's, Claude Sonnet 5.5; published in brackets. Uploads use the
ten-session rerun (B below) for Agent Mesh and Deep Agents. The Google ADK and Microsoft Agent Framework
records are from the original runs, which are not published as raw data.

| Framework | Tables | DABstep | 40 turns | Uploads | Logs |
|---|---:|---:|---:|---:|---:|
| Deep Agents | 5.1× (5.3×) | **0.92× (1.2×)** | 3.8× (4.0×) | 1.1× (1.2×) | 3.1× (3.4×) |
| Google ADK, as installed | 8.0× (8.3×) | 2.2× (2.3×) | 29× (30×) | 5.3× (5.3×) | stopped |
| Google ADK, caching on | 5.3× (5.5×) | 0.92× (0.96×) | 3.9× (4.1×) | 0.86× (0.87×) | 49× (52×) |
| Microsoft Agent Framework, as installed | 10× (10×) | 2.6× (2.8×) | 27× (29×) | 5.5× (5.6×) | no valid run |
| Microsoft Agent Framework, caching on | 7.3× (7.6×) | 2.1× (2.2×) | 25× (27×) | 4.0× (4.1×) | 30× (32×) |

As installed, Google ADK and Microsoft Agent Framework cost 2.2 to 29 times as much as Agent Mesh
(published: 2.3 to 30).

## Accounting gate

55 of 59 arms pass at 0.00%. The other four, each checked:

- The decision-node arms (monitor `sam-wf-jev`, ticket routing `sam-decision`, `sam-decision-escalate`)
  send the decision model's calls to OpenRouter, which the Anthropic proxy does not see; their
  Anthropic calls match the proxy exactly, as in the published runs.
- Delegation `da-chain`: one attempt was cut by an upstream disconnect
  (`RemoteProtocolError: peer closed connection`), set aside in `da-chain-all.infra-errors.jsonl`
  and run again, as the harness does for Agent Mesh's infrastructure errors. The proxy log equals the
  kept records plus that attempt to the token (720 calls = 618 + 102).

## The runtime study

*Serve More AI Agent Traffic per CPU Core*, re-run on one dedicated c7g.4xlarge (November 19), all five
frameworks on the same server, same levels and three repetitions (`overhead/prod/aws/`). Agent Mesh
is the `sam` of release 2.588.1's app image; every other image installs from the hash-pinned
`overhead/prod/locks/requirements-*.txt`, taken from this run. Published in brackets.

```bash
python -m analysis.runtime_table --dir overhead/prod/out/aws-2588 \
  --tags sam=-aws-2588,da=-aws-2588,adk=-aws-2588,maf=-aws-2588,strands=-aws-2588
```

| Framework | Peak turns/s | At 600 users | App CPU ms/turn, 200 users | Total CPU ms/turn | p95 at 400 users | Idle / peak MB |
|---|---:|---:|---:|---:|---:|---|
| Agent Mesh | 242 (247) | 236 (241) | 16.6 (16.4) | 24.5 (24.1) | 2.6 s (2.5 s) | 263 / 910 (240 / 917) |
| Deep Agents | **104 (78)** | **96 (78)** | **39.0 (44.0)** | 43.4 (47.7) | **4.6 s (14.8 s)** | 538 / 682 (525 / 676) |
| Google ADK | 47 (48) | 42 (44) | 87.5 (84.5) | 95.4 (92.4) | 14.0 s (13.6 s) | 587 / 1,083 (673 / 1,085) |
| Microsoft Agent Framework | 93 (94) | 92 (93) | 43.0 (42.5) | 43.2 (42.7) | 4.6 s (4.5 s) | 499 / 736 (498 / 735) |
| Strands Agents | 40 (40) | 39 (39) | 91.2 (91.3) | 116.5 (115.9) | 20.0 s (20.5 s) | 376 / 1,100 (376 / 1,068) |

Agent Mesh, Google ADK, Microsoft Agent Framework and Strands Agents reproduce within about 3%. Deep
Agents does not: 33% more turns per second at its peak and a much shorter tail. So Agent Mesh's
throughput lead over Deep Agents is 2.3× here, not 3.2×, and its application-CPU lead 2.3×, not 2.7×.

The difference is Deep Agents' own dependencies. The published run installed them unpinned, and
between November 10 and 18 patch and minor releases of the `anthropic` SDK, `langgraph-checkpoint`
and its Postgres saver, `psycopg`, `httpx2` and FastAPI shipped. Follow-up run D above alternates the
two package sets on one server across every load level: the November 10 packages reproduce the
published Deep Agents figures, and the November 18 packages give these.

## Harness defects found and fixed during the reproduction

- The log-investigation corpus (`data/logsession/logs/*.log`) was missing from the repository: a
  `*.log` ignore rule kept it out. Committed.
- The Deep Agents arm of the orders API needs `BENCH_API_TOOLS=1` (the published runs set it); the
  driver now does. The first run without it failed every session and was discarded.
- The incident's window proxy read no usage straight from the API, which compresses responses, so
  it neither logged usage nor enforced the 200,000-token window. It now asks for an uncompressed
  response. No request in either run came near the window (peaks of 41,000 and 77,000 tokens), so
  no result depended on it; the incident family was re-run so its gate passes.
- On Docker with Kubernetes (Colima with k3s), image garbage collection deleted the benchmark image
  between stacks; `REPRODUCE.md` now asks for Docker without Kubernetes.
