"""DABstep task prompt, identical for both arms except where the files live.

Adapted from DABstep's own chat_llm_task_prompt (vendor/prompts.py): the
question, the answer guidelines, and the instruction to read the documentation
first. The FINAL ANSWER line is ours, so one extractor grades both arms.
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
