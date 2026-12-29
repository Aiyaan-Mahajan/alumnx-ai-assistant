"""Ask the real agent 30 questions and score the answers: python -m evals.run  (needs GEMINI_API_KEY)

Uses a temporary database. "expect" lists text that must appear ("a|b" means either).
"unanswerable" questions pass only if the agent says the information is not available.
"""
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/eval.db"

from sqlalchemy import func, select

from app import agent, db
from app.db import Conversation, LLMCall, Message, User, session


def ask(case: dict) -> tuple[bool, str, float]:
    with session() as s:
        user = User(memory=[])
        s.add(user)
        s.flush()
        conv = Conversation(user_id=user.id)
        s.add(conv)
        s.flush()
        message = Message(conversation_id=conv.id, role="user", text=case["q"])
        s.add(message)
        s.flush()
        ids = user.id, conv.id, message.id
    started = time.monotonic()
    try:
        reply = agent.handle_message(*ids, case["q"])
    except Exception as e:
        return False, f"ERROR {type(e).__name__}: {e}", time.monotonic() - started
    text = reply.text.lower()
    ok = all(any(option in text for option in e.split("|")) for e in case.get("expect", []))
    ok = ok and not any(bad in text for bad in case.get("forbid", []))
    if case.get("unanswerable"):
        ok = ok and reply.answered is False
    return ok, reply.text, time.monotonic() - started


def main():
    db.init()
    cases = json.loads(Path(__file__).with_name("questions.json").read_text())
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(ask, cases))
    for case, (ok, text, _) in zip(cases, results):
        if not ok:
            print(f"FAIL  {case['q']}\n      {text}\n")
    with session() as s:
        cost = s.scalar(select(func.sum(LLMCall.cost_usd))) or 0
    times = sorted(r[2] for r in results)
    print(f"{sum(r[0] for r in results)}/{len(cases)} passed | median {times[len(times) // 2]:.1f}s | "
          f"${cost:.4f} total, ${cost / len(cases):.5f} per question")


if __name__ == "__main__":
    main()
