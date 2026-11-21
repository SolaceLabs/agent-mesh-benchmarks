# Other model families: GPT-6 and Gemini 4 Neon (November 19, 2026)

The cost study's workloads on OpenAI's GPT-6 Sol and GPT-6 Luna and on Google's Gemini 4 Neon, with Agent Mesh
release 2.588.1 (release container) against Deep Agents 0.7.34, the same tasks and instructions as the Claude runs.
Raw results: release `model-families-2026-11-19` (`model-families-results.tar.zst`, extract at the repository
root).

## How each model was reached

- **GPT-6 Sol and Luna:** through Solace's internal OpenAI-compatible LiteLLM proxy to Amazon Bedrock, Chat
  Completions on both sides. To re-run them, point the harness at your own OpenAI-compatible endpoint for these
  models (`LITELLM_BASE` in the env file); prices and caching then follow that endpoint. Agent Mesh used its OpenAI provider (`openai/<model>`), Deep Agents LangChain's `ChatOpenAI`
  (`common/chat_models.py`). Priced at the proxy's Bedrock rates (`common/pricing.py`).
- **Gemini 4 Neon:** straight to the Gemini API. Agent Mesh used its Gemini provider (`gemini/<model>`), Deep
  Agents LangChain's `ChatGoogleGenerativeAI`. Priced at the Gemini API's standard tier as published on November
  19 ($3 input, $0.15 cached, $15 output per million tokens, thinking billed as output); secondary sources, check
  against Google's pricing page.
- Neither side sends a temperature or a thinking setting unless noted, so each model runs at its defaults
  (Neon: thinking level HIGH).

Checks before any run (`scripts/probe_openai_cache.py`, `probe_openai_growth.py`, `probe_gemini.py`): both
routes cache prompts with no cache marker, for both frameworks, and reuse a growing conversation (Bedrock fully;
Gemini in coarse chunks that lag the newest turns). Every arm passes the accounting gate
(`python -m analysis.gate_all results/gpt6-* results/gemini-*`).

## Results

Agent Mesh's mean cost per run as a multiple of Deep Agents' (`python -m analysis.gpt6_summary`; Gemini rows from
the same records). Accuracy is Agent Mesh / Deep Agents.

| Workload | Claude Sonnet 5.5 | GPT-6 Sol | GPT-6 Luna | Gemini 4 Neon |
|---|---:|---:|---:|---:|
| Tables, 28 tasks | 0.20× | 0.22× (69/84, 82/84 with the fix · 82/84) | 0.22× (69/84, 76/84 with the fix · 79/84) | 0.50× (28/28 · 28/28), one run per task |
| 40-turn sessions, wide tables | 0.18× | 0.19× (120/120 · 120/120) | 0.21× (117/120 with the fix · 120/120) | 0.46× (120/120 · 120/120) |
| 40-turn sessions, smaller tables | 0.49× | 0.50× (120/120 · 120/120) | 0.46× (119/120 with the fix · 110/120) | 1.07× (120/120 · 120/120) |
| Log investigation, 18 turns | 0.32× | 0.31× (54/54 · 54/54) | 0.29× (46/54 · 53/54) | 0.41× (54/54 · 54/54) |
| File uploads, 15 turns | 0.91× | 0.49× (45/45 · 45/45) | 0.46× (44/45 · 45/45) | 1.12× (45/45 · 45/45) |
| DABstep | 1.08× | 0.90× (52% · 53%), 100 questions | 1.08× (5/10 · 4/10), 10 | 0.83× (7/10 · 7/10), 10 |
| 80 tools, short tasks | 1.41× | 1.52× (73/75 · 75/75) | 1.52× (74/75 · 75/75) | 1.35× (25/25 · 25/25), one run per task |

Three runs per task or session unless noted. Spend: $50.03 on GPT-6, $94.25 on Gemini (`python -m scripts.tap_spend`).

## Findings

- **Split tables (fixed in Agent Mesh after 2.588.1; the fix runs used a build that is not a public release yet).** GPT-6 models sometimes write a table's header in the
  reply and only the rows in the template. Release 2.588.1 surrounds rendered template output with blank lines,
  which splits the table. With the fix (2.588.1 plus that fix, arm `sam-tablefix`, `gpt6-longsession-tablefix`),
  GPT-6 Sol tables go from 69 to 82 of 84 and Luna's sessions from 82–102 to 117–119 of 120 turns, at the same cost.
- **Gemini narrows Agent Mesh's lead** (`python -m analysis.model_decompose results/gemini-*/gemini-4-neon`):
  - Neon thinks about five times as much per call on Agent Mesh's requests (800–880 tokens against 165–217 on the
    table tasks), billed as output. At thinking level MEDIUM on both sides (`agent-thinking.yaml`,
    `BENCH_THINKING_EFFORT=medium`), the pilot tables go from 0.60× to 0.44×.
  - On uploads Neon reads the 240 KB handbook with `artifact_grep` and paged `load_artifact` windows (41 loads,
    about 12.7k characters each) where GPT-6 searches it with short Python. Agent Mesh replaces earlier turns'
    tool results with a placeholder, so Neon re-reads the same windows each turn. Uncached input is 62% of Agent
    Mesh's upload cost; MEDIUM thinking does not help (1.27×).
  - Gemini's implicit cache lags the newest turns and misses on parallel first calls, which weighs more on
    Agent Mesh's smaller prompts.
- **Python tool schema (all models).** `execute_python_code`'s `input_artifacts` is advertised as an array of
  objects with required `content`, `filename`, `version` and `mime_type`, while its description asks for file
  names; the Python tool SDK does not unwrap `Optional[List[Artifact]]` before mapping it. Calls work only because
  the runtime reads the names from the code.

## Harness defects found on the way

- A tap from an earlier day still held 127.0.0.1 on a port; a container-mode tap bound to 0.0.0.0 started
  cleanly and the Deep Agents client reached the stale one. Taps now refuse a port that already answers on
  loopback. The affected attempt is in `results/gpt6-invalid-stale-tap` and was re-run.
- Agent Mesh's Gemini provider needs a `/v1beta` base; the first Gemini smoke without it is in
  `results/invalid-gemini-smoke-404`.
