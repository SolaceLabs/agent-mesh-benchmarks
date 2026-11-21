"""Generate the routing probes: an orchestrator with five specialist peers, each
of which knows a few facts no one else does, and questions that each need one
peer (or two, or none). A probe passes when the reply carries the facts and the
orchestrator called exactly the peers the question needs.

  python -m routeprobe.gen

Writes arms/sam/config/agent-router.yaml and data/routeprobe/tasks.jsonl.
"""

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

PEERS = {
    "HRPolicy": ("HR policy", "HR policy: vacation, leave, benefits and expense rules for employees.",
                 "Employees get 23 vacation days a year. At most 5 unused days carry over to the next year. "
                 "Parental leave is 16 weeks."),
    "ITHelpdesk": ("IT helpdesk", "IT helpdesk: laptops, VPN, passwords and software access.",
                   "The east region VPN server is vpn-east.example.internal. A new laptop takes 4 business days "
                   "to arrive. Password resets use the self-service code PW-4471."),
    "Facilities": ("Facilities", "Facilities: office buildings, desks, parking and meeting rooms.",
                   "Parking garage B opens at 6:30. Meeting room Atlas seats 14 people. Hot desks are booked "
                   "through the front desk."),
    "Legal": ("Legal", "Legal: contracts, NDAs and compliance review.",
              "The standard NDA term is 3 years. Any contract above 250,000 dollars needs legal review. "
              "Data processing agreements are signed by the privacy office."),
    "TravelDesk": ("Travel desk", "Travel desk: flights, hotels and travel booking rules.",
                   "Flights under 6 hours are booked in economy. The hotel cap is 240 dollars a night. "
                   "Trips are booked at least 14 days ahead."),
}

TASKS = [
    ("rp-hr-1", "How many vacation days do I get each year?", ["23"], ["HRPolicy"]),
    ("rp-hr-2", "If I don't use all my vacation, how many days can I carry over?", ["5"], ["HRPolicy"]),
    ("rp-it-1", "What's the VPN server for the east region?", ["vpn-east"], ["ITHelpdesk"]),
    ("rp-it-2", "How long does a new laptop take to arrive?", ["4"], ["ITHelpdesk"]),
    ("rp-fac-1", "What time does parking garage B open?", ["6:30"], ["Facilities"]),
    ("rp-fac-2", "How many people fit in meeting room Atlas?", ["14"], ["Facilities"]),
    ("rp-legal-1", "How long is our standard NDA term?", ["3 year"], ["Legal"]),
    ("rp-legal-2", "Above what contract value do we need legal review?", ["250"], ["Legal"]),
    ("rp-travel-1", "What's the nightly hotel cap when I travel for work?", ["240"], ["TravelDesk"]),
    ("rp-two-1", "Two questions: what's the hotel cap per night, and how many vacation days do I get?",
     ["240", "23"], ["HRPolicy", "TravelDesk"]),
    ("rp-none-1", "What is 17 times 3?", ["51"], []),
]

ORCHESTRATOR = ("You answer employee questions. Company facts live with the specialist agents: delegate every "
                "question about company policy, IT, facilities, legal or travel to the right specialist, and "
                "answer general questions yourself.")


def app(name: str, display: str, description: str, instruction: str, allow: list[str]) -> str:
    slug = name.lower()
    return f"""  - name: router_{slug}
    broker:
      dev_mode: true
    app_config:
      agent_name: "{name}"
      display_name: "{display}"
      namespace: ${{NAMESPACE, solace-agent-mesh}}
      supports_streaming: true

      model:
        model: ${{BENCH_MODEL, claude-sonnet-5-5}}
        api_base: ${{BENCH_ANTHROPIC_BASE_URL, https://api.anthropic.com}}
        api_key: ${{ANTHROPIC_API_KEY}}

      instruction: {json.dumps(instruction)}
      max_llm_calls_per_task: 20

      agent_card:
        description: {json.dumps(description)}
      agent_card_publishing: {{ interval_seconds: 10 }}
      agent_discovery: {{ enabled: true }}
      inter_agent_communication:
        allow_list: {json.dumps(allow)}
        request_timeout_seconds: 600

      session_service:
        type: sql
        database_url: "sqlite:///${{BENCH_STATE_DIR}}/{slug}-sessions.db"
        default_behavior: "PERSISTENT"
      artifact_service:
        type: filesystem
        base_path: ${{BENCH_STATE_DIR}}/artifacts
        artifact_scope: namespace
"""


def main() -> None:
    header = ("# Routing probes (routeprobe/gen.py, generated): BenchAgent delegates to five\n"
              "# specialist peers that each answer only from facts in their instruction.\n"
              "apps:\n")
    apps = [app("BenchAgent", "Orchestrator", "Orchestrator: answers employee questions with the specialists.",
                ORCHESTRATOR, list(PEERS))]
    for name, (display, description, facts) in PEERS.items():
        apps.append(app(name, display, description,
                        f"You are the {display} specialist. Answer only from these facts: {facts} "
                        "If the question is not covered by them, say so.", []))
    (ROOT / "arms" / "sam" / "config" / "agent-router.yaml").write_text(header + "\n".join(apps))

    out = ROOT / "data" / "routeprobe"
    out.mkdir(parents=True, exist_ok=True)
    with (out / "tasks.jsonl").open("w") as f:
        for task_id, question, expect, peers in TASKS:
            f.write(json.dumps({"taskId": task_id, "turns": [question], "expect": expect, "peers": peers}) + "\n")
    print(f"{len(TASKS)} probes, {len(PEERS)} peers")


if __name__ == "__main__":
    main()
