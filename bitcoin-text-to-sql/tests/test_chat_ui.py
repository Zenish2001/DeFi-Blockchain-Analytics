"""Tests for the /ask route of chat_ui.py: caching, history and rate limits.
Gemini is replaced with a fake, so no API key is needed."""

import json

import pytest

import chat_ui
import sql_engine as se


@pytest.fixture()
def client(db, monkeypatch):
    calls = []

    def fake(prompt):
        calls.append(prompt)
        if "weather" in prompt.split("Question:")[-1]:
            return json.dumps({"sql": "CANNOT_ANSWER", "explanation": "off topic"})
        return json.dumps({"sql": "SELECT COUNT(*) AS n FROM blocks", "explanation": "Counts blocks."})

    monkeypatch.setattr(se, "_gemini", fake)
    monkeypatch.setattr(chat_ui, "DB_PATH", db)
    chat_ui._cache.clear()
    chat_ui._ask_log.clear()
    chat_ui._day.update(date=None, count=0)
    c = chat_ui.app.test_client()
    c.calls = calls
    return c


def ask(c, question, history=None):
    return c.post("/ask", json={"question": question, "history": history or []}).get_json()


def test_repeat_question_is_cached(client):
    first = ask(client, "How many blocks?")
    again = ask(client, "  how many BLOCKS ")
    assert first["rows"] == [[3]] and not first.get("cached")
    assert again["cached"] and again["rows"] == [[3]]
    assert len(client.calls) == 1


def test_follow_ups_are_not_cached(client):
    h = [{"question": "biggest blocks?", "sql": "SELECT height FROM blocks"}]
    ask(client, "How many blocks?", h)
    ask(client, "How many blocks?", h)
    assert len(client.calls) == 2


def test_cannot_answer_is_cached(client):
    assert ask(client, "weather tomorrow?")["cannot_answer"]
    assert ask(client, "weather tomorrow?")["cached"]


def test_cached_answers_skip_rate_limit(client, monkeypatch):
    monkeypatch.setattr(chat_ui, "ASKS_PER_MINUTE", 1)
    ask(client, "How many blocks?")
    assert ask(client, "How many blocks?")["cached"]
    assert "Too many" in ask(client, "something new")["error"]


def test_spoofed_forwarded_for_is_ignored(client, monkeypatch):
    monkeypatch.setattr(chat_ui, "ASKS_PER_MINUTE", 1)
    client.post("/ask", json={"question": "q1"}, headers={"X-Forwarded-For": "1.1.1.1"})
    r = client.post("/ask", json={"question": "q2"}, headers={"X-Forwarded-For": "2.2.2.2"}).get_json()
    assert "Too many" in r["error"]


def test_bad_history_is_dropped(client):
    r = ask(client, "How many blocks?", [{"question": 1}, "junk", {"question": "a", "sql": "SELECT 1"}])
    assert "rows" in r
    assert "Q: a\nSQL: SELECT 1" in client.calls[0]
