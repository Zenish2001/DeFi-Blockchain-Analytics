# Bitcoin Text-to-SQL

Ask questions about real Bitcoin blocks in plain English. Gemini writes the SQL, and it runs read-only on data synced from my own Bitcoin Core node.

**[Live demo](https://btc.zenishborad.me)**

![Bitcoin Text-to-SQL](../docs/bitcoin.png)

## What you can do

- **Ask** things like *"Which 5 transactions moved the most BTC?"* and see the SQL, a one-line explanation of it, the result, a chart when it fits, and how long it took. Download results as CSV.
- **Ask follow-ups** like *"now only the top 3"* or *"and per day?"*: the last three questions and their SQL go along as context.
- **Cached answers**: a repeated standalone question (including the example buttons) is answered from memory without calling Gemini or counting against the limits.
- **Self-correction**: if the generated SQL fails (wrong column, syntax error), the error goes back to Gemini once and the fixed query runs. The page says when that happened.
- **Explore** every synced block, its largest transactions, and each transaction's inputs and outputs.
- **See the dataset** at a glance: blocks, transactions, fees, addresses and output types (SegWit, Taproot, legacy).
- **Check the accuracy**: my 12-question benchmark, with the misses shown.

Questions that aren't about this data (*"What's the weather?"*) are declined instead of answered with made-up SQL.

## Skills shown

| Area | What this project uses |
|---|---|
| Blockchain data | Bitcoin Core JSON-RPC (`getblock` verbosity 2), UTXO model (inputs, outputs, fees) |
| Data engineering | Normalized SQLite schema, indexes, resumable sync |
| AI | Gemini Text-to-SQL with JSON output, schema + domain notes + few-shot examples in the prompt, conversation context, error-driven self-repair, refusing off-topic questions, benchmarking |
| Backend | Python, Flask, SQL safety (read-only connection, SQLite authorizer allowing only reads, single statement, time and row limits), rate limiting |
| Testing | pytest suite with a synthetic database and a fake LLM (no API key needed), run by GitHub Actions |
| Frontend | JavaScript, SVG charts, block and transaction explorer |
| DevOps | Docker, Gunicorn, AWS EC2 |

## Requirements

- Python 3.10+
- A free [Gemini API key](https://aistudio.google.com/apikey)
- A `bitcoin.db`. To build one: a synced [Bitcoin Core](https://bitcoincore.org/en/download/) node with RPC enabled, then `ingest.py`
- Optional: Docker

## How it works

```
Bitcoin Core node ──RPC──> ingest.py ──> SQLite (blocks, transactions, tx_inputs, tx_outputs)
                                                │
Your question + schema ──> Gemini 2.5 Flash ──> SQL ──> read-only query ──> result on the page
```

1. **`ingest.py`** calls `getblock` (verbosity 2) on my node and writes normalized rows. It resumes from where it stopped and can run on a schedule.
2. **`sql_engine.py`** (shared by the web app, CLI and benchmark) sends Gemini the schema with its column comments, notes on the data (values are in BTC, `time` is unix epoch, the coinbase is `tx_index = 0`, ...), a few worked examples and any earlier questions in the conversation. Gemini answers with JSON: the SQL and a one-line explanation, or `CANNOT_ANSWER`.
3. The SQL must be a single `SELECT`. It runs on a read-only connection with a SQLite **authorizer that only permits reads**, a **15-second limit** and a **500-row cap**. If it fails with an SQL error, Gemini gets one chance to fix it. The public demo also allows **6 questions a minute per visitor**.

## Accuracy

12 questions with known answers, from easy to hard, comparing the results of Gemini's SQL with my reference SQL: **9 of 12 correct (75%)**. The three misses are medium and hard questions involving rankings and per-block aggregation. Details in `test_results.txt`, and on the live page.

Two of those misses returned the right data in a different shape (columns swapped, or the block height without the count), which the exact-match grader counts as wrong. `test_cases.py --fair` grades on the data instead: column order doesn't matter, and a result may have extra or fewer columns as long as the shared ones match row for row. The prompt now also tells the model to return the identifier plus the ranked value, with the identifier first. `test_results.txt` was recorded in July 2026, before these prompt changes and before the one-retry self-repair (December 2026); re-run the benchmark to update it. None of the three misses was an SQL error, so self-repair would not have changed them.

## Run it

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=your_key

# 1. sync blocks from your node (credentials via environment variables)
export BITCOIN_RPC_USER=... BITCOIN_RPC_PASS=...
python ingest.py --db bitcoin.db --schema schema.sql

# 2. start the web app
python chat_ui.py --db bitcoin.db          # http://localhost:5000

# command line only (omit the question for an interactive session with follow-ups)
python text_to_sql.py "how many blocks are there?" --db bitcoin.db

# benchmark (--fair: compare the data, not column order; --extended: 7 more
# questions on fees, dates, addresses and spent outputs)
python test_cases.py --db bitcoin.db --with-llm --fair --extended

# the three questions chosen to break the system
python hard_test_cases.py --db bitcoin.db

# unit tests (no API key or database needed)
pip install pytest && python -m pytest tests
```

**Docker** (used for the live demo): the image doesn't contain the database. Mount it read-only:

```bash
docker build -t btc-sql .
docker run -p 8000:8000 -e GEMINI_API_KEY=... -v /path/to/data:/data:ro btc-sql
```

Behind a reverse proxy (nginx, a load balancer), add `-e TRUST_PROXY=1` so the per-visitor limit uses the `X-Forwarded-For` address. Without a proxy, leave it off: otherwise anyone could fake that header to get around the limit. `GEMINI_MODEL` overrides the model (default `gemini-2.5-flash`).

## Screenshots

`screenshots.py` captures the README images from a running copy of the app, so they always match the current page. Start the app on the real database, then:

```bash
pip install playwright && playwright install chromium
python screenshots.py --url http://localhost:5000
```

It writes `docs/bitcoin.png` (an answered question), `docs/bitcoin-dataset.png`, `docs/bitcoin-explorer.png` and `docs/bitcoin-accuracy.png`. The question uses one Gemini call.

## Files

| File | Purpose |
|---|---|
| `schema.sql` | The four tables and their indexes |
| `ingest.py` | Syncs blocks from Bitcoin Core over RPC |
| `sql_engine.py` | Text-to-SQL core: prompt, Gemini call, safety checks, query runner, self-repair, benchmark grader |
| `chat_ui.py` | Flask web app (question box, explorer, stats) |
| `templates/`, `static/` | The web page |
| `text_to_sql.py` | Same pipeline from the command line |
| `test_cases.py`, `test_results.txt` | The 12-question benchmark and its results |
| `hard_test_cases.py` | Three hard questions that break the system |
| `screenshots.py` | Captures the README screenshots from the running app |
| `tests/` | Unit tests for `sql_engine.py` and the web app's `/ask` route |
| `fetch_prices.py` | Optional BTC price history table |
