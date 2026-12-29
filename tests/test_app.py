import pytest

from fastapi import HTTPException

from app import config, jobs, llm, main, sentiment
from tests import fakes
from tests.test_units import RESUME, pdf


def start(client):
    return client.post("/api/conversations").json()["id"]


def say(client, conv, text):
    r = client.post(f"/api/conversations/{conv}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()["reply"]


def upload(client, conv, name="cv.pdf", data=None):
    return client.post(f"/api/conversations/{conv}/resume", files={"file": (name, data or pdf(RESUME))}).json()["reply"]


def admin(client):
    assert client.post("/api/admin/login", json={"password": "test-password"}).status_code == 200
    return client.get("/api/admin/overview?days=7").json()


def test_grounded_answer_with_source_and_usage(client):
    reply = say(client, start(client), "What is the fee for the accelerator?")
    assert reply["payload"]["sources"] and "evil.example" not in reply["text"]
    stages = {s["stage"] for s in reply["usage"]["stages"]}
    assert {"understand", "kb_search", "answer"} <= stages and reply["usage"]["cost_usd"] > 0


def test_history_and_memory_reach_the_model(client, models):
    conv = start(client)
    say(client, conv, "I live in Pune, what programs do you have?")
    say(client, conv, "When is the next cohort?")
    assert "I live in Pune" in models.prompts[-1]
    say(client, start(client), "What does it cost?")  # a new chat still knows the lasting fact
    assert "Lives in Pune" in models.prompts[-1]


def test_long_chats_are_summarised(client, models):
    conv = start(client)
    for i in range(14):
        say(client, conv, f"What is the fee? number{i}x")
    assert "Earlier in this chat: The user asked about programs." in models.prompts[-1]
    assert "number0x" not in models.prompts[-1] and "number12x" in models.prompts[-1]


def test_resume_flow_ranks_and_filters(client, models):
    conv = start(client)
    assert say(client, conv, "Review my resume and suggest jobs")["payload"]["ask_resume"]
    reply = upload(client, conv)
    found = reply["payload"]["jobs"]
    assert [j["title"] for j in found] == ["AI Engineer", "Backend Developer"]  # poor fit dropped, no duplicates
    assert found[0]["url"] == fakes.JOBS[0]["url"] and found[0]["score"] > found[1]["score"] and found[0]["reason"]
    assert not any("asha@example.com" in p or "98765" in p for p in models.prompts)
    assert say(client, conv, "Find more jobs")["payload"]["jobs"][0]["score"]
    assert fakes.posted == []


def test_bad_upload_and_portal_down(client, monkeypatch):
    conv = start(client)
    assert "PDF or Word" in upload(client, conv, "x.txt", b"hello")["text"]

    def down():
        raise ConnectionError("https://api.alumnx.com/mcp/secret")
    monkeypatch.setattr(jobs, "server", down)
    text = say(client, conv, "find jobs")["text"]
    assert "can't reach" in text and "secret" not in text


def test_model_failure_keeps_the_question(client, monkeypatch):
    conv = start(client)

    def fail(*_):
        raise llm.LLMError("down")
    monkeypatch.setattr(llm, "generate", fail)
    assert say(client, conv, "What is the fee?")["payload"]["error"]
    assert len(client.get(f"/api/conversations/{conv}").json()["messages"]) == 2


def test_daily_budget_stops_spending(client, monkeypatch):
    conv = start(client)
    say(client, conv, "What is the fee?")
    monkeypatch.setattr(config, "DAILY_COST_LIMIT_USD", 0)
    assert "usage limit" in say(client, conv, "What is the fee?")["text"]


def test_users_cannot_see_each_other(client, other_client):
    conv = start(client)
    reply = say(client, conv, "What is the fee?")
    other_client.get("/api/conversations")
    assert other_client.get(f"/api/conversations/{conv}").status_code == 404
    assert other_client.post(f"/api/conversations/{conv}/messages", json={"text": "x"}).status_code == 404
    assert other_client.put(f"/api/messages/{reply['id']}/feedback", json={"rating": "happy"}).status_code == 404


def test_human_rating_beats_ai_estimate(client):
    first, second = start(client), start(client)
    reply = say(client, first, "What is the fee?")
    say(client, second, "This is useless, what is the refund policy?")
    assert sentiment.evaluate_pending() == 2
    assert sentiment.evaluate_pending() == 0  # nothing new, so no tokens are spent again
    assert client.put(f"/api/messages/{reply['id']}/feedback", json={"rating": "happy"}).status_code == 200
    data = admin(client)
    assert data["sentiment"] == {"human": {"happy": 1, "neutral": 0, "not_happy": 0},
                                 "ai": {"happy": 0, "neutral": 0, "not_happy": 1}}
    assert "refund" in data["unanswered"][0]["text"]
    detail = client.get(f"/api/admin/conversations/{first}").json()
    assert detail["queries"][0]["rating"] == "happy" and detail["usage"]["cost_usd"] > 0
    assert data["totals"]["queries"] == 2 and sum(d["tokens"] for d in data["daily"]) == data["totals"]["tokens"]


def test_dashboard_needs_the_password(client):
    assert client.get("/api/admin/overview").status_code == 401
    assert client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    for cookie in ("9999999999.abc", "x", "²."):
        with pytest.raises(HTTPException):
            main.require_admin(cookie)


def test_delete_my_data(client):
    conv = start(client)
    upload(client, conv)
    assert client.delete("/api/me").json()["deleted"]
    assert client.get("/api/conversations").json() == {"conversations": [], "resume_on_file": False}
    assert admin(client)["conversations"] == []


@pytest.mark.parametrize("text", ["", "x" * 2001])
def test_message_length_is_checked(client, text):
    assert client.post(f"/api/conversations/{start(client)}/messages", json={"text": text}).status_code == 422
