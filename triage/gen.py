"""Ticket-triage tasks: route one customer-support ticket at a time to its category.

Source: the Bitext customer-support dataset (26,872 labelled tickets, 11
categories), downloaded separately from
https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset
It has its own licence (CDLA-Sharing-1.0), so neither it nor the sample in data/triage/ is
committed or published with results. A stratified sample of 11 tickets per category, fixed
seed. Every arm gets the same category descriptions: the agents in their prompt, the decision
node as its question's criteria.

  python -m triage.gen <path to bitext.csv>
"""

import json
import pathlib
import sys

import pandas as pd

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "triage"
SEED = 20261030
PER_CATEGORY = 11

CATEGORIES = {
    "ACCOUNT": "Creating, deleting, editing or switching an account, registration problems, or recovering a password",
    "CANCEL": "The fee or penalty for cancelling",
    "CONTACT": "Reaching customer service or a human agent",
    "DELIVERY": "Delivery options and how long delivery takes",
    "FEEDBACK": "A complaint or a review",
    "INVOICE": "Checking or getting an invoice",
    "ORDER": "Placing, changing, cancelling or tracking an order",
    "PAYMENT": "Payment methods or a problem with a payment",
    "REFUND": "Refund policy, getting a refund or tracking one",
    "SHIPPING": "Setting up or changing a shipping address",
    "SUBSCRIPTION": "Subscribing to or leaving the newsletter",
}

PROMPT = ("Classify this customer support ticket into exactly one category.\n\nCategories:\n{categories}\n\n"
          "Reply with only the category name.\n\nTicket: {ticket}")


def category_list() -> str:
    return "\n".join(f"- {name}: {desc}" for name, desc in CATEGORIES.items())


def main() -> None:
    src = pd.read_csv(sys.argv[1])
    sample = src.groupby("category").sample(n=PER_CATEGORY, random_state=SEED).reset_index(drop=True)
    OUT.mkdir(parents=True, exist_ok=True)
    tasks = []
    for i, row in sample.iterrows():
        tasks.append({"taskId": f"triage-{i:03d}", "label": row["category"], "intent": row["intent"],
                      "ticket": row["instruction"], "files": [],
                      "turns": [PROMPT.format(categories=category_list(), ticket=row["instruction"])],
                      "workflowInputs": [{"ticket": row["instruction"]}]})
    (OUT / "tasks.jsonl").write_text("\n".join(json.dumps(t) for t in tasks) + "\n")
    print(f"{len(tasks)} triage tasks written to {OUT / 'tasks.jsonl'}")


if __name__ == "__main__":
    main()
