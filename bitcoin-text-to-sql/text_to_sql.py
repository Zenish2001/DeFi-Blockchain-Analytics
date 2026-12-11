#!/usr/bin/env python3
"""
text_to_sql.py - Ask a question about the Bitcoin database from the command line.
Same pipeline as the web app (see sql_engine.py).

Setup:
  pip3 install -r requirements.txt
  export GEMINI_API_KEY=your_key

Usage:
  python3 text_to_sql.py "how many blocks are there?" --db bitcoin.db
  python3 text_to_sql.py --db bitcoin.db            # interactive, with follow-ups
"""

import argparse
import os
import sys

from sql_engine import CANNOT_ANSWER, QueryError, answer, extract_schema, generate_sql

# Re-exported for older scripts that import them from here.
__all__ = ["extract_schema", "generate_sql", "generate_sql_text"]


def generate_sql_text(question, schema):
    """SQL string only (CANNOT_ANSWER for off-topic questions)."""
    return generate_sql(question, schema)[0]


def print_result(r, limit=50):
    if r.get("cannot_answer"):
        print("This question can't be answered from the Bitcoin database.")
        if r.get("explanation"):
            print(f"  ({r['explanation']})")
        return
    if r.get("sql"):
        print(f"\n--- SQL{' (repaired after an error)' if r.get('repaired') else ''} ---\n{r['sql']}")
    if r.get("explanation"):
        print(f"-- {r['explanation']}")
    if r.get("error"):
        print(f"\nERROR: {r['error']}")
        return
    print("\n--- answer ---")
    cols, rows = r["cols"], r["rows"]
    if cols:
        print(" | ".join(cols))
    for row in rows[:limit]:
        print(" | ".join("NULL" if v is None else str(v) for v in row))
    if not rows:
        print("(no rows)")
    elif len(rows) > limit:
        print(f"... {len(rows) - limit} more rows")


def main():
    ap = argparse.ArgumentParser(description="Plain English -> SQL over a Bitcoin SQLite database")
    ap.add_argument("question", nargs="?", help="question (quote it); omit for interactive mode")
    ap.add_argument("--db", required=True, help="path to the SQLite database")
    ap.add_argument("--no-exec", action="store_true", help="only print the generated SQL")
    args = ap.parse_args()

    if not os.path.exists(args.db):
        sys.exit(f"database not found: {args.db}")

    if args.no_exec:
        if not args.question:
            sys.exit("--no-exec needs a question")
        sql, expl = generate_sql(args.question, extract_schema(args.db))
        print(sql if sql != CANNOT_ANSWER else "CANNOT_ANSWER")
        if expl:
            print(f"-- {expl}")
        return

    if args.question:
        print_result(answer(args.question, args.db, max_rows=0, timeout_s=120))
        return

    history = []
    print("Ask about the Bitcoin data. Follow-up questions work. Ctrl-D to quit.")
    while True:
        try:
            q = input("\n? ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not q:
            continue
        try:
            r = answer(q, args.db, history=history, max_rows=0, timeout_s=120)
        except QueryError as e:
            print(f"ERROR: {e}")
            continue
        print_result(r)
        if r.get("sql") and not r.get("error"):
            history.append({"question": q, "sql": r["sql"]})


if __name__ == "__main__":
    main()
