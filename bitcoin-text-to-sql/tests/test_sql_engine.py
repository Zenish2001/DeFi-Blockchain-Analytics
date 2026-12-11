"""Tests for sql_engine.py. They use a tiny database built from schema.sql and a
fake LLM, so they need no Gemini key or Bitcoin node:  python -m pytest tests"""

import json
import os
import sqlite3
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import sql_engine as se  # noqa: E402


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "btc.db"
    conn = sqlite3.connect(path)
    conn.executescript(open(os.path.join(ROOT, "schema.sql")).read())
    for h in range(3):
        conn.execute("INSERT INTO blocks (hash, height, time, n_tx, size) VALUES (?, ?, ?, ?, ?)",
                     (f"b{h}", 100 + h, 1_600_000_000 + h * 600, 2, 1000 + h))
        for i in range(2):
            txid = f"t{h}{i}"
            conn.execute("INSERT INTO transactions (txid, block_hash, tx_index, vsize, fee) VALUES (?, ?, ?, ?, ?)",
                         (txid, f"b{h}", i, 200, None if i == 0 else 0.0001 * (h + 1)))
            conn.execute("INSERT INTO tx_outputs (txid, n, value, address) VALUES (?, 0, ?, ?)",
                         (txid, 6.25 if i == 0 else h + 1.5, f"addr{h}"))
    conn.commit()
    conn.close()
    se._schema_cache.clear()
    return str(path)


def fake_llm(*responses):
    """An llm(prompt) that returns the given responses in order and records prompts."""
    calls = []

    def llm(prompt):
        calls.append(prompt)
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        return r if isinstance(r, str) else json.dumps(r)

    llm.calls = calls
    return llm


# ----------------------------------------------------------- parsing
def test_parse_json_response():
    assert se.parse_response('{"sql": "SELECT 1", "explanation": "one"}') == ("SELECT 1", "one")


def test_parse_cannot_answer():
    sql, expl = se.parse_response('{"sql": "CANNOT_ANSWER", "explanation": "weather"}')
    assert sql == se.CANNOT_ANSWER and expl == "weather"


def test_parse_falls_back_to_fenced_sql():
    assert se.parse_response("Here is the query:\n```sql\nSELECT COUNT(*) FROM blocks\n```") == \
        ("SELECT COUNT(*) FROM blocks", "")


# ------------------------------------------------------------ safety
@pytest.mark.parametrize("sql", [
    "SELECT 1", "select * from blocks;", "WITH x AS (SELECT 1) SELECT * FROM x",
    "SELECT 'a;b' AS s",  # semicolon inside a string is fine
])
def test_read_only_accepts(sql):
    assert se.is_read_only(sql)


@pytest.mark.parametrize("sql", [
    "DELETE FROM blocks", "DROP TABLE blocks", "SELECT 1; DROP TABLE blocks",
    "PRAGMA table_info(blocks)", "ATTACH DATABASE 'x' AS y",
])
def test_read_only_rejects(sql):
    assert not se.is_read_only(sql)


def test_authorizer_blocks_writes_even_if_precheck_is_bypassed(db):
    with pytest.raises(se.QueryError, match="read-only"):
        se.run_query(db, "WITH x AS (SELECT 1) INSERT INTO sync_state VALUES ('a', 'b')")


def test_timeout(db):
    slow = ("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) "
            "SELECT COUNT(*) FROM c")
    with pytest.raises(se.QueryError) as e:
        se.run_query(db, slow, timeout_s=0.2)
    assert e.value.timeout


def test_row_cap(db):
    cols, rows, capped = se.run_query(db, "SELECT * FROM tx_outputs", max_rows=4)
    assert len(rows) == 4 and capped


# ---------------------------------------------------------- pipeline
def test_answer_happy_path(db):
    llm = fake_llm({"sql": "SELECT COUNT(*) AS n FROM blocks", "explanation": "Counts blocks."})
    r = se.answer("how many blocks?", db, llm=llm)
    assert r["rows"] == [[3]] and r["cols"] == ["n"] and not r["repaired"]
    assert "Counts blocks." == r["explanation"]
    assert "unixepoch" in llm.calls[0]  # domain notes are in the prompt


def test_answer_repairs_bad_sql(db):
    llm = fake_llm({"sql": "SELECT COUNT(*) FROM block", "explanation": ""},
                   {"sql": "SELECT COUNT(*) FROM blocks", "explanation": "fixed"})
    r = se.answer("how many blocks?", db, llm=llm)
    assert r["repaired"] and r["rows"] == [[3]]
    assert "no such table" in r["first_error"]
    assert "no such table" in llm.calls[1]  # the error was sent back


def test_answer_gives_up_after_one_repair(db):
    llm = fake_llm({"sql": "SELECT nope FROM blocks", "explanation": ""})
    r = se.answer("q", db, llm=llm)
    assert "no such column" in r["error"] and len(llm.calls) == 2


def test_answer_refuses_writes_without_repair(db):
    llm = fake_llm({"sql": "DELETE FROM blocks", "explanation": ""})
    r = se.answer("delete everything", db, llm=llm)
    assert "read-only" in r["error"] and len(llm.calls) == 1


def test_answer_cannot_answer(db):
    r = se.answer("weather?", db, llm=fake_llm({"sql": "CANNOT_ANSWER", "explanation": "off topic"}))
    assert r["cannot_answer"] and r["sql"] is None


def test_history_goes_into_prompt(db):
    llm = fake_llm({"sql": "SELECT 1", "explanation": ""})
    se.answer("now only the top 3", db, llm=llm,
              history=[{"question": "biggest blocks?", "sql": "SELECT height FROM blocks ORDER BY size DESC"}])
    assert "biggest blocks?" in llm.calls[0] and "ORDER BY size DESC" in llm.calls[0]


# ----------------------------------------------------------- grading
def test_results_match_ignores_column_order_and_extra_columns():
    gold = [(656900, 1531614), (656899, 1513115)]
    assert se.results_match(gold, [(1531614, 656900), (1513115, 656899)])  # swapped columns
    assert se.results_match([(651881, 3153)], [(651881,)])                 # id only
    assert not se.results_match(gold, [(656899, 1513115), (656900, 1531614)])  # wrong order of rows
    assert not se.results_match([(656901, 1.0)], [("00000abc",)])           # different answer
    assert se.results_match([(0.1 + 0.2,)], [(0.3,)])                      # float noise
