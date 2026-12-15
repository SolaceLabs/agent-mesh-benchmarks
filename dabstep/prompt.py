# SPDX-FileCopyrightText: 2026 Solace Corporation
# SPDX-FileCopyrightText: 2025 Alexander David Egg, Martin Iglesias Goyanes, Andreu Mora, Friso H. Kingma, Thomas Wolf, Leandro Von Werra
# SPDX-License-Identifier: Apache-2.0 AND CC-BY-4.0
"""DABstep task prompt, identical for both arms except where the files live.

TEMPLATE is adapted from chat_llm_task_prompt in DABstep (vendor/prompts.py), (c) 2025 by the
DABstep authors, licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/):
https://huggingface.co/spaces/adyen/DABstep/blob/d4431c2e4a695cbe43c33aab2adaa304a37ae64a/baseline/prompts.py

Changes from the original:
- The data files are named, with where they are for each arm, instead of a data directory path.
- The two reminders to read the documentation are one instruction that names manual.md and
  payments-readme.md.
- The sentences around the question and the guidelines are reworded.
- A FINAL ANSWER line is added, so one extractor grades both arms.
"""

CONTEXT_FILES = ["payments.csv", "fees.json", "manual.md", "payments-readme.md",
                 "merchant_data.json", "merchant_category_codes.csv", "acquirer_countries.csv"]

TEMPLATE = """You are an expert data analyst and you will answer a factoid question using the data files {location}: {files}.
Read the documentation files (manual.md and payments-readme.md) and use what they say in your reasoning before answering.

Question: {question}

Guidelines you MUST follow when answering: {guidelines}

End your reply with a single line of the form:
FINAL ANSWER: <answer>"""

LOCATION = {
    "sam": "attached to this conversation",
    "da": "in the directory {DATA_DIR}",
}


def build(arm_family: str, question: str, guidelines: str) -> str:
    return TEMPLATE.format(location=LOCATION[arm_family], files=", ".join(CONTEXT_FILES),
                           question=question, guidelines=guidelines)
