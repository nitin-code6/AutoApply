"""Your saved answers, found even when a form words the question differently.

db.find_answer matches wording variants strictly (spelling, word order). When that finds nothing, one short AI
check compares the new question with your saved ones; a match is accepted only when it asks for exactly the same
fact. The new wording is then saved too, so next time it is found at once without the AI.
"""
from jobbot.ai import llm
from jobbot.core import db

MATCH_PROMPT = """You match a job application question to the candidate's saved questions.
A match means the saved question asks for exactly the same fact, so its saved answer is correct for the new question
as it stands. A different country, city, number, skill, tool, duration, language or subject is NOT a match.
Return JSON only: {"match": <number of the matching saved question, or null>}"""


def find(conn, question: str):
    """The saved answer for this question, or None."""
    row = db.find_answer(conn, question)
    if row:
        return row
    saved = list(db.all_answers(conn))[:80]
    if not saved:
        return None
    listed = "\n".join(f"{i}. {r['question']}" for i, r in enumerate(saved, 1))
    try:
        reply = llm.ask_json(MATCH_PROMPT, f"SAVED QUESTIONS:\n{listed}\n\nNEW QUESTION:\n{question}", purpose="form")
    except llm.LLMError:
        return None
    n = reply.get("match") if isinstance(reply, dict) else None
    if not isinstance(n, int) or not 1 <= n <= len(saved):
        return None
    db.save_answer(conn, question, saved[n - 1]["answer"])  # this wording is known from now on
    print(f"  saved answer reused for {question!r} (same as {saved[n - 1]['question']!r})")
    return db.find_answer(conn, question)
