"""The four skill-test arms: their agent configs (generated here, checked in under arms/sam/config/) and
how each arm's skill set is selected.

  one-skills         one agent BenchAgent; skills finance-memos and support-replies attached, UNSCOPED rules
  one-skills-scoped  the same agent and config; the SCOPED rules (the article's own mitigation, a curated control)
  one-skills-vague   the same agent; skills fo-standards and cx-standards, both described "Team standards", UNSCOPED rule
                     bodies (an unhelpful menu: is the right skill still loaded?)
  one-prompt         one agent, no skills; both unscoped rule blocks in its instruction
  peers              orchestrator BenchAgent + FinanceAgent + SupportAgent, each specialist with only its team's rules

Skill selection. A config only NAMES skills (`skills: - name: finance-memos`); the bundle is found by the
STR in the directory SAM_SKILLS_DIR points at. one-skills and one-skills-scoped therefore share one config and differ
only in which data/skilltest/skills-* directory scripts/run_skilltest.sh copies into the stack's own
$state/skills and exports as SAM_SKILLS_DIR (a copy, because `sam run` writes its built-in sam-* skills
into that directory at start-up). The other two arms get an empty SAM_SKILLS_DIR copy.

  python -m skilltest.arms            # print agent -> instruction chars, tools, skills for every arm
  python -m skilltest.arms --write    # (re)write the four configs
  python -m skilltest.arms --check    # exit 1 when a config on disk differs from what this module generates
"""

import argparse
import pathlib
import sys

import yaml

from skilltest import rules

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "arms" / "sam" / "config"
MODEL = "${BENCH_MODEL, claude-sonnet-5-5}"
MAX_LLM_CALLS = 40
BASE_INSTRUCTION = "You are an assistant for a retail company's back office."
ORCHESTRATOR_INSTRUCTION = ("You are an orchestrator for a retail company's back office. Delegate each document to the agent "
                            "that owns it and have that agent save the file under the requested name; do not rewrite the "
                            "documents yourself.")
FINANCE_AGENT_LINE = "You write finance memos for Finance Operations."
SUPPORT_AGENT_LINE = "You write replies to customers for Customer Support."
ORCHESTRATOR_CARD = "Orchestrator: routes requests to specialist agents and presents their results."
FINANCE_CARD = "Finance agent: writes finance memos."
SUPPORT_CARD = "Support agent: writes replies to customers."

ARMS = {
    "one-skills": {"config": "agent-skill-one-skills.yaml", "skills": "skills-unscoped"},
    "one-skills-scoped": {"config": "agent-skill-one-skills-scoped.yaml", "skills": "skills-scoped"},
    "one-skills-vague": {"config": "agent-skill-one-skills-vague.yaml", "skills": "skills-vague"},
    "one-prompt": {"config": "agent-skill-one-prompt.yaml", "skills": None},
    "peers": {"config": "agent-skill-peers.yaml", "skills": None},
}
SKILL_ARMS = tuple(a for a, d in ARMS.items() if d["skills"])


def skill_names(arm: str) -> list[str]:
    return [name for name, _ in rules.SKILL_VARIANTS[ARMS[arm]["skills"]]]


def finance_block() -> str:
    return rules.block(rules.FINANCE_RULES).rstrip("\n")


def support_block() -> str:
    return rules.block(rules.SUPPORT_RULES).rstrip("\n")


def one_prompt_instruction() -> str:
    return (f"{BASE_INSTRUCTION}\n\n## {rules.FINANCE_HEADING}\n{finance_block()}\n\n"
            f"## {rules.SUPPORT_HEADING}\n{support_block()}")


def finance_agent_instruction() -> str:
    return f"{FINANCE_AGENT_LINE}\n\n{finance_block()}"


def support_agent_instruction() -> str:
    return f"{SUPPORT_AGENT_LINE}\n\n{support_block()}"


def yaml_string(text: str, indent: int) -> str:
    """A YAML value for `text`: a double-quoted scalar for one line, a `|-` block scalar for several."""
    if "\n" not in text:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    pad = " " * indent
    return "|-\n" + "\n".join(pad + line if line else "" for line in text.split("\n"))


def app(name: str, agent: str, display: str, instruction: str, *, sessions_db: str, card: str | None = None,
        allow_list: list[str], skills: list[str] = ()) -> str:
    peer_block = ""
    if card:
        peer_block = (f'      agent_card:\n        description: "{card}"\n'
                      "      agent_card_publishing: { interval_seconds: 10 }\n      agent_discovery: { enabled: true }\n")
    allow = "[" + ", ".join(f'"{a}"' for a in allow_list) + "]"
    request_timeout = "        request_timeout_seconds: 600\n" if allow_list else ""
    skill_block = "      skills:\n" + "".join(f"        - name: {s}\n" for s in skills) if skills else ""
    return f"""  - name: {name}
    broker:
      dev_mode: true
    app_config:
      agent_name: "{agent}"
      display_name: "{display}"
      namespace: ${{NAMESPACE, solace-agent-mesh}}
      supports_streaming: true

      model:
        model: {MODEL}
        api_base: ${{BENCH_ANTHROPIC_BASE_URL, https://api.anthropic.com}}
        api_key: ${{ANTHROPIC_API_KEY}}

      instruction: {yaml_string(instruction, 8)}
      max_llm_calls_per_task: {MAX_LLM_CALLS}

{peer_block}      inter_agent_communication:
        allow_list: {allow}
{request_timeout}
      session_service:
        type: sql
        database_url: "sqlite:///${{BENCH_STATE_DIR}}/{sessions_db}"
        default_behavior: "PERSISTENT"
      artifact_service:
        type: filesystem
        base_path: ${{BENCH_STATE_DIR}}/artifacts
        artifact_scope: namespace

{skill_block}      tools:
        - tool_type: builtin
          tool_name: "load_artifact"
"""


def header(lines: list[str]) -> str:
    return "".join(f"# {l}\n" if l else "#\n" for l in lines) + "apps:\n"


def config_text(arm: str) -> str:
    if arm in SKILL_ARMS:
        head = header([
            f"Skill-test arm {arm}: ONE agent (BenchAgent) that loads the two teams' house rules as",
            "skills on demand (the design the article recommends). The config only names the skills; which rule text they",
            f"carry is chosen by SAM_SKILLS_DIR (scripts/run_skilltest.sh copies data/skilltest/{ARMS[arm]['skills']}",
            "into the stack's own skills directory). one-skills and one-skills-scoped share skill names and so share a",
            "config text; one-skills-vague names fo-standards and cx-standards. load_artifact is the builtin that makes",
            "the product's file-saving guidance available. No peers: the embedded Orchestrator and Activity Monitor must",
            "not be offered as delegation targets.",
        ])
        return head + app("bench_agent", "BenchAgent", "Benchmark agent", BASE_INSTRUCTION,
                          sessions_db="agent-sessions.db", allow_list=[], skills=skill_names(arm))
    if arm == "one-prompt":
        head = header([
            "Skill-test arm one-prompt: ONE agent (BenchAgent), no skills; both teams' house rules (unscoped wording, the",
            "same sentences as the unscoped skills) sit in its instruction under one heading per team.",
        ])
        return head + app("bench_agent", "BenchAgent", "Benchmark agent", one_prompt_instruction(),
                          sessions_db="agent-sessions.db", allow_list=[])
    head = header([
        "Skill-test arm peers: an orchestrator (BenchAgent) delegates each document to the specialist that owns it;",
        "FinanceAgent and SupportAgent each carry only their own team's rules (unscoped wording) in their instruction.",
        "No skills. All three share one artifact store, so the specialist saves the file under the requested name.",
    ])
    return (head
            + app("bench_orchestrator", "BenchAgent", "Orchestrator", ORCHESTRATOR_INSTRUCTION,
                  sessions_db="agent-sessions.db", card=ORCHESTRATOR_CARD, allow_list=["FinanceAgent", "SupportAgent"])
            + "\n"
            + app("bench_finance", "FinanceAgent", "Finance agent", finance_agent_instruction(),
                  sessions_db="finance-sessions.db", card=FINANCE_CARD, allow_list=[])
            + "\n"
            + app("bench_support", "SupportAgent", "Support agent", support_agent_instruction(),
                  sessions_db="support-sessions.db", card=SUPPORT_CARD, allow_list=[]))


def describe(arm: str, config_dir: pathlib.Path = CONFIG_DIR) -> list[dict]:
    """One dict per agent of the arm's config: name, instruction chars, tools, skills, allow_list, model, max calls, card."""
    doc = yaml.safe_load((config_dir / ARMS[arm]["config"]).read_text())
    out = []
    for entry in doc["apps"]:
        cfg = entry["app_config"]
        out.append({"agent": cfg["agent_name"], "instruction": cfg["instruction"],
                    "instructionChars": len(cfg["instruction"]),
                    "tools": [t.get("tool_name") or t.get("group_name") for t in cfg.get("tools") or []],
                    "skills": [s["name"] for s in cfg.get("skills") or []],
                    "allowList": (cfg.get("inter_agent_communication") or {}).get("allow_list"),
                    "model": cfg["model"]["model"], "maxLlmCalls": cfg["max_llm_calls_per_task"],
                    "card": (cfg.get("agent_card") or {}).get("description")})
    return out


def print_table(config_dir: pathlib.Path = CONFIG_DIR) -> None:
    print(f"{'arm':<19}{'agent':<14}{'instruction':>12}  {'tools':<14}{'skills':<34}{'allow_list':<28}skills dir")
    for arm, d in ARMS.items():
        for a in describe(arm, config_dir):
            print(f"{arm:<19}{a['agent']:<14}{a['instructionChars']:>12}  {','.join(a['tools']):<14}"
                  f"{','.join(a['skills']) or '-':<34}{','.join(a['allowList'] or []) or '[]':<28}{d['skills'] or '-'}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    stale = []
    for arm, d in ARMS.items():
        path, text = CONFIG_DIR / d["config"], config_text(arm)
        if args.write:
            path.write_text(text)
            print(f"wrote {path.relative_to(ROOT)}")
        elif args.check and (not path.exists() or path.read_text() != text):
            stale.append(path.name)
    if stale:
        print(f"stale or missing configs: {stale}", file=sys.stderr)
        return 1
    if not args.write and not args.check:
        print_table()
    return 0


if __name__ == "__main__":
    sys.exit(main())
