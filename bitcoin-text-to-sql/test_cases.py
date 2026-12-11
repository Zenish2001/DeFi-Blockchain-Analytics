#!/usr/bin/env python3
"""
test_cases.py - Task 5: 12 text-to-SQL test cases of varying difficulty.

Run (gold answers only):
  python3 test_cases.py --db bitcoin.db

Also compare against LLM:
  python3 test_cases.py --db /abs/path.db --with-llm
  python3 test_cases.py --db /abs/path.db --with-llm --fair   # column order doesn't matter
  python3 test_cases.py --db /abs/path.db --with-llm --fair --extended   # + 7 more questions
"""

import argparse
import os
import sqlite3
import sys
import time

from sql_engine import results_match

TESTS = [
    ("easy", "How many blocks are stored in the database?",
     "SELECT COUNT(*) FROM blocks;"),
    ("easy", "What is the height of the latest block?",
     "SELECT MAX(height) FROM blocks;"),
    ("easy", "What is the hash of the block at the minimum height?",
     "SELECT hash FROM blocks WHERE height = (SELECT MIN(height) FROM blocks);"),
    ("easy", "How many transactions are stored in total?",
     "SELECT COUNT(*) FROM transactions;"),
    ("medium", "How many transactions are in the most recent block?",
     "SELECT n_tx FROM blocks WHERE height = (SELECT MAX(height) FROM blocks);"),
    ("medium", "Which block height has the most transactions?",
     "SELECT height, n_tx FROM blocks ORDER BY n_tx DESC LIMIT 1;"),
    ("medium", "List the 5 largest blocks by size in bytes with their heights.",
     "SELECT height, size FROM blocks ORDER BY size DESC LIMIT 5;"),
    ("medium", "What is the average number of transactions per block?",
     "SELECT AVG(n_tx) FROM blocks;"),
    ("hard", "What is the total number of transaction outputs in the database?",
     "SELECT COUNT(*) FROM tx_outputs;"),
    ("hard", "How many distinct output addresses appear in the database?",
     "SELECT COUNT(DISTINCT address) FROM tx_outputs WHERE address IS NOT NULL;"),
    ("hard", "What is the largest single transaction output value in BTC?",
     "SELECT MAX(value) FROM tx_outputs;"),
    ("hard", "Which block has the largest total output value across all its transactions?",
     "SELECT b.height, SUM(o.value) as total_value FROM tx_outputs o "
     "JOIN transactions t ON o.txid = t.txid "
     "JOIN blocks b ON t.block_hash = b.hash "
     "GROUP BY b.height ORDER BY total_value DESC LIMIT 1;"),
]

# Extra questions on fees, dates, addresses and the UTXO links between tables.
# Not part of the original 12 in test_results.txt; run with --extended.
EXTENDED = [
    ("easy", "What is the total of all transaction fees in BTC?",
     "SELECT SUM(fee) FROM transactions;"),
    ("medium", "How many outputs pay to native SegWit (P2WPKH) addresses?",
     "SELECT COUNT(*) FROM tx_outputs WHERE script_pubkey_type = 'witness_v0_keyhash';"),
    ("medium", "On which date was the earliest block in the database mined?",
     "SELECT date(MIN(time), 'unixepoch') FROM blocks;"),
    ("medium", "Which transaction paid the highest fee?",
     "SELECT txid, fee FROM transactions WHERE fee IS NOT NULL ORDER BY fee DESC LIMIT 1;"),
    ("hard", "Which address received the most BTC in total?",
     "SELECT address, SUM(value) AS total FROM tx_outputs WHERE address IS NOT NULL "
     "GROUP BY address ORDER BY total DESC LIMIT 1;"),
    ("hard", "How many transactions were confirmed on each day?",
     "SELECT date(b.time, 'unixepoch') AS day, COUNT(*) FROM transactions t "
     "JOIN blocks b ON b.hash = t.block_hash GROUP BY day ORDER BY day;"),
    ("hard", "How many outputs created in these blocks were spent by a later transaction in the database?",
     "SELECT COUNT(*) FROM tx_outputs o WHERE EXISTS "
     "(SELECT 1 FROM tx_inputs i WHERE i.prev_txid = o.txid AND i.prev_vout = o.n);"),
]


def run(db_path, sql):
    uri = f"file:{os.path.abspath(db_path)}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        rows = conn.execute(sql).fetchall()
        return rows, None
    except sqlite3.Error as e:
        return None, str(e)
    finally:
        conn.close()


def fmt(rows):
    if rows is None:
        return None
    if len(rows) == 1 and len(rows[0]) == 1:
        return rows[0][0]
    return rows


def generate_with_retry(gen_sql, q, schema, retries=5, delay=15):
    for attempt in range(retries):
        try:
            return gen_sql(q, schema)
        except Exception as e:
            err = str(e)
            if "503" in err or "UNAVAILABLE" in err or "429" in err or "EXHAUSTED" in err:
                wait = delay * (attempt + 1)
                print(f"  API busy, waiting {wait}s... (attempt {attempt+1}/{retries})")
                time.sleep(wait)
            else:
                raise
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--with-llm", action="store_true")
    ap.add_argument("--extended", action="store_true",
                    help=f"also run the {len(EXTENDED)} extra questions (fees, dates, addresses)")
    ap.add_argument("--fair", action="store_true",
                    help="ignore column order and extra columns when comparing results")
    args = ap.parse_args()

    if not os.path.exists(args.db):
        sys.exit(f"database not found: {args.db}")

    gen_sql = None
    schema = None
    if args.with_llm:
        try:
            from sql_engine import extract_schema
            from text_to_sql import generate_sql_text
            gen_sql = generate_sql_text
            schema = extract_schema(args.db)
        except Exception as e:
            sys.exit(f"could not load text_to_sql.py: {e}")

    passed = 0
    failed = 0
    tests = TESTS + (EXTENDED if args.extended else [])
    for i, (level, q, gold) in enumerate(tests, 1):
        gold_rows, gold_err = run(args.db, gold)
        gold_ans = fmt(gold_rows) if gold_err is None else f"ERROR: {gold_err}"

        print(f"\n=== Test {i} [{level}] ===")
        print(f"Q:    {q}")
        print(f"SQL:  {gold}")
        print(f"ANS:  {gold_ans}")

        if gen_sql:
            # wait 13 seconds between calls to stay under 5/min free tier limit
            if i > 1:
                print("  (waiting 13s for rate limit...)")
                time.sleep(13)

            llm = generate_with_retry(gen_sql, q, schema)
            if llm is None:
                print("LLM: FAILED after retries")
                failed += 1
                continue

            llm_rows, llm_err = run(args.db, llm)
            llm_ans = fmt(llm_rows) if llm_err is None else f"ERROR: {llm_err}"
            exact = (llm_err is None) and (llm_ans == gold_ans)
            # Fair grading: same rows, but column order and extra/missing
            # identifier columns don't count as wrong (see sql_engine.results_match).
            ok = exact or (args.fair and llm_err is None and results_match(gold_rows, llm_rows))
            if ok:
                passed += 1
            else:
                failed += 1
            print(f"LLM SQL: {llm}")
            print(f"LLM ANS: {llm_ans}")
            note = "" if exact or not ok else " (same data, different columns)"
            print(f"RESULT:  {'✅ PASS' if ok else '❌ FAIL'}{note}")

    if gen_sql:
        total = passed + failed
        print(f"\n==== {passed}/{total} passed ====")


if __name__ == "__main__":
    main()
