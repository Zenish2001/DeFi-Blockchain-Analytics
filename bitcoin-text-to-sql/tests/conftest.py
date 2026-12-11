"""Shared fixture: a tiny database built from schema.sql (3 blocks, 6 txs)."""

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
