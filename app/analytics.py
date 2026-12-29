"""Numbers for the dashboard, computed from the same rows the chat writes."""
from collections import Counter, defaultdict
from datetime import timedelta, timezone

from sqlalchemy import select

from .db import Conversation, Feedback, LLMCall, Message, now, session

IST = timezone(timedelta(hours=5, minutes=30))
RATINGS = ("happy", "neutral", "not_happy")


def usage_of(calls: list[LLMCall]) -> dict:
    stages = defaultdict(lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
    for c in calls:
        row = stages[c.stage]
        row["model"] = c.model
        row["calls"] += 1
        row["input_tokens"] += c.input_tokens
        row["output_tokens"] += c.output_tokens
        row["cost_usd"] += c.cost_usd
    return {"input_tokens": sum(c.input_tokens for c in calls), "output_tokens": sum(c.output_tokens for c in calls),
            "cost_usd": sum(c.cost_usd for c in calls), "stages": [{"stage": k, **v} for k, v in stages.items()]}


def sentiment_of(rows: list[Feedback]) -> dict | None:
    """What the user said always beats what the AI guessed."""
    human = [f for f in rows if f.source == "human"]
    pick = max(human or rows, key=lambda f: (f.created_at, f.id), default=None)
    return {"rating": pick.rating, "source": pick.source, "reason": pick.reason} if pick else None


def _group(rows, attribute):
    groups = defaultdict(list)
    for r in rows:
        groups[getattr(r, attribute)].append(r)
    return groups


def _period(s, start, end) -> dict:
    questions = s.scalars(select(Message).where(Message.role == "user", Message.created_at >= start,
                                                Message.created_at < end)).all()
    calls = s.scalars(select(LLMCall).where(LLMCall.created_at >= start, LLMCall.created_at < end)).all()
    return {"questions": questions, "calls": calls, "totals": {
        "conversations": len({q.conversation_id for q in questions}), "queries": len(questions),
        "tokens": sum(c.input_tokens + c.output_tokens for c in calls), "cost_usd": sum(c.cost_usd for c in calls)}}


def overview(days: int) -> dict:
    today = now().astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days - 1)
    end = today + timedelta(days=1)
    with session() as s:
        current = _period(s, start, end)
        previous = _period(s, start - timedelta(days=days), start)["totals"]
        questions, calls = current["questions"], current["calls"]
        ids = {q.conversation_id for q in questions}
        conversations = s.scalars(select(Conversation).where(Conversation.id.in_(ids))).all()
        feedback = s.scalars(select(Feedback).where(Feedback.conversation_id.in_(ids))).all()
        unanswered_ids = s.scalars(select(Message.query_id).where(
            Message.conversation_id.in_(ids), Message.answered.is_(False))).all()

    by_conversation, calls_by_conversation = _group(feedback, "conversation_id"), _group(calls, "conversation_id")
    questions_by_conversation = _group(questions, "conversation_id")
    split = {source: Counter() for source in ("human", "ai")}
    rows = []
    for c in conversations:
        sentiment = sentiment_of(by_conversation[c.id])
        if sentiment:
            split[sentiment["source"]][sentiment["rating"]] += 1
        usage = usage_of(calls_by_conversation[c.id])
        rows.append({"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat(),
                     "queries": len(questions_by_conversation[c.id]), "sentiment": sentiment,
                     **{k: usage[k] for k in ("input_tokens", "output_tokens", "cost_usd")}})
    replies_rated = Counter(f.rating for f in feedback if f.source == "human")

    daily = {(start + timedelta(days=i)).date().isoformat(): {"tokens": 0, "cost_usd": 0.0} for i in range(days)}
    for c in calls:
        day = daily[c.created_at.astimezone(IST).date().isoformat()]
        day["tokens"] += c.input_tokens + c.output_tokens
        day["cost_usd"] += c.cost_usd
    unanswered = {i for i in unanswered_ids if i}
    return {
        "totals": current["totals"], "previous": previous,
        "categories": dict(Counter(q.category or "other" for q in questions)),
        "sentiment": {source: {r: counts[r] for r in RATINGS} for source, counts in split.items()},
        "waiting": sum(1 for r in rows if not r["sentiment"]),
        "replies_rated": {r: replies_rated[r] for r in RATINGS},
        "daily": [{"date": d, **v} for d, v in daily.items()],
        "stages": sorted(usage_of(calls)["stages"], key=lambda r: -r["cost_usd"]),
        "unanswered": [{"text": q.text[:200], "conversation_id": q.conversation_id}
                       for q in sorted(questions, key=lambda q: q.id, reverse=True) if q.id in unanswered][:10],
        "conversations": sorted(rows, key=lambda r: r["updated_at"], reverse=True)[:100],
    }


def conversation_detail(conversation_id: str) -> dict | None:
    with session() as s:
        conv = s.get(Conversation, conversation_id)
        if not conv:
            return None
        messages = s.scalars(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)).all()
        calls = s.scalars(select(LLMCall).where(LLMCall.conversation_id == conversation_id)).all()
        feedback = s.scalars(select(Feedback).where(Feedback.conversation_id == conversation_id)).all()
    by_query = _group(calls, "query_id")
    ratings = {f.message_id: f.rating for f in feedback if f.source == "human"}
    replies = {m.query_id: m for m in messages if m.role == "assistant"}
    return {"id": conv.id, "title": conv.title, "sentiment": sentiment_of(feedback), "usage": usage_of(calls),
            "queries": [{"question": m.text, "category": m.category, "usage": usage_of(by_query[m.id]),
                         "reply": replies[m.id].text if m.id in replies else None,
                         "rating": ratings.get(replies[m.id].id) if m.id in replies else None}
                        for m in messages if m.role == "user"]}
