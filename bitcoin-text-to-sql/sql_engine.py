"""
sql_engine.py - The Text-to-SQL core shared by the web app (chat_ui.py),
the command line (text_to_sql.py) and the benchmark (test_cases.py).

  question (+ recent conversation) + annotated schema + examples
      -> Gemini (JSON: sql + one-line explanation)
      -> safety checks -> read-only, time-limited query
      -> on an SQL error, one repair round with the error sent back to Gemini
"""

import json
import os
import re
import sqlite3
import time

MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
CANNOT_ANSWER = "CANNOT_ANSWER"

SYSTEM_PROMPT = """\
You are an expert Bitcoin data analyst who writes SQLite queries.
You answer questions about a SQLite database of Bitcoin blocks synced from a
Bitcoin Core node (getblock verbosity 2). Respond with JSON only:
  {"sql": "<one SQLite SELECT statement>", "explanation": "<one short sentence>"}
If the question cannot be answered from this database (weather, stock prices,
general knowledge, live mempool, anything outside these tables), respond with
  {"sql": "CANNOT_ANSWER", "explanation": "<why, in one short sentence>"}

Rules:
- Exactly one read-only statement (SELECT or WITH ... SELECT). Never modify data.
- Use only tables and columns that exist in the schema.
- When the question asks "which" block/transaction/address, return its
  identifier (block height, txid or address) AND the value it was ranked by.
- Put the identifier column first and the measured value second.
- Add LIMIT for lists (default 10 if the question gives no number), and give
  computed columns readable aliases.
- Never select the raw hex columns (transactions.hex, *_hex, txinwitness)
  unless the question asks for them.
"""

DOMAIN_NOTES = """\
Notes about the data:
- All values (tx_outputs.value, transactions.fee) are in BTC, not satoshis.
  1 BTC = 100000000 satoshis. A fee rate in sat/vB is fee * 1e8 / vsize.
- blocks.time and blocks.mediantime are unix epoch seconds:
  use datetime(time, 'unixepoch') or date(time, 'unixepoch') to show dates.
- The coinbase (mining reward) transaction has tx_index = 0, its input has
  coinbase IS NOT NULL, and its fee is NULL or 0. Exclude it (tx_index > 0)
  for questions about "transactions moving BTC", fees or fee rates.
- A transaction's total sent value is SUM(tx_outputs.value) over its outputs.
- Block-level joins: transactions.block_hash = blocks.hash;
  outputs and inputs join on txid. Spent outputs: tx_inputs.prev_txid/prev_vout
  point to tx_outputs.txid/n (only if that earlier tx is in the database).
- script_pubkey_type values include pubkeyhash (legacy P2PKH), scripthash (P2SH),
  witness_v0_keyhash (P2WPKH), witness_v0_scripthash (P2WSH),
  witness_v1_taproot (Taproot), nulldata (OP_RETURN), multisig, pubkey.
- Only a range of blocks is synced, not the whole chain.
"""

EXAMPLES = [
    ("Which 5 transactions moved the most BTC?",
     "SELECT t.txid, SUM(o.value) AS total_btc FROM transactions t "
     "JOIN tx_outputs o ON o.txid = t.txid WHERE t.tx_index > 0 "
     "GROUP BY t.txid ORDER BY total_btc DESC LIMIT 5"),
    ("What is the average fee rate in each block?",
     "SELECT b.height, AVG(t.fee * 1e8 / t.vsize) AS avg_sat_per_vb FROM blocks b "
     "JOIN transactions t ON t.block_hash = b.hash WHERE t.tx_index > 0 AND t.fee IS NOT NULL "
     "GROUP BY b.height ORDER BY b.height"),
    ("How many blocks were mined each day?",
     "SELECT date(time, 'unixepoch') AS day, COUNT(*) AS blocks FROM blocks "
     "GROUP BY day ORDER BY day"),
]

HISTORY_TURNS = 3  # previous question/SQL pairs sent for follow-up questions


# ----------------------------------------------------------------- schema
_schema_cache = {}


def extract_schema(db_path):
    """CREATE statements (with their comments) for every table and index.
    Cached: the database is opened read-only, so the schema can't change."""
    key = os.path.abspath(db_path)
    if key not in _schema_cache:
        conn = sqlite3.connect(f"file:{key}?mode=ro", uri=True)
        rows = conn.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
            "ORDER BY type DESC, name"
        ).fetchall()
        conn.close()
        _schema_cache[key] = "\n".join(r[0].strip() + ";" for r in rows)
    return _schema_cache[key]


# ------------------------------------------------------------ prompt/LLM
def build_prompt(question, schema, history=None, error=None):
    parts = [f"Database schema:\n{schema}", DOMAIN_NOTES, "Examples:"]
    for q, s in EXAMPLES:
        parts.append(f"Q: {q}\n{json.dumps({'sql': s, 'explanation': '...'})}")
    if history:
        parts.append("Earlier in this conversation (the new question may refer to it):")
        for h in history[-HISTORY_TURNS:]:
            parts.append(f"Q: {h.get('question', '')}\nSQL: {h.get('sql', '')}")
    parts.append(f"Question: {question}")
    if error:
        parts.append(
            f"Your previous SQL for this question was:\n{error['sql']}\n"
            f"It failed with: {error['message']}\nReturn corrected SQL."
        )
    return "\n\n".join(parts)


_client = None


def _gemini(prompt):
    global _client
    from google import genai
    from google.genai import types

    if _client is None:
        _client = genai.Client()
    resp = _client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0,
            response_mime_type="application/json",
        ),
    )
    return resp.text or ""


def clean_sql(text):
    """Strip markdown fences and chatter around a bare SQL answer."""
    text = (text or "").strip()
    if CANNOT_ANSWER in text.upper():
        return CANNOT_ANSWER
    text = re.sub(r"```(?:sql|sqlite)?", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"^(sqlite|sql|here\s+is.*?:|answer:)\s*", "", text, flags=re.IGNORECASE).strip()
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if re.match(r"^\s*(select|with)\b", line, flags=re.IGNORECASE):
            text = "\n".join(lines[i:])
            break
    return text.strip()


def parse_response(text):
    """-> (sql, explanation). Accepts the JSON answer, or bare SQL as a fallback."""
    text = (text or "").strip()
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if m:
        try:
            d = json.loads(m.group(0))
            sql = str(d.get("sql", "")).strip()
            expl = str(d.get("explanation", "")).strip()
            if sql.upper().startswith(CANNOT_ANSWER):
                return CANNOT_ANSWER, expl
            return clean_sql(sql), expl
        except (json.JSONDecodeError, AttributeError):
            pass
    return clean_sql(text), ""


def generate_sql(question, schema, history=None, error=None, llm=None):
    """-> (sql, explanation). sql is CANNOT_ANSWER for off-topic questions.
    llm is injectable for tests: a function prompt -> response text."""
    raw = (llm or _gemini)(build_prompt(question, schema, history, error))
    return parse_response(raw)


# ----------------------------------------------------------------- safety
_ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
# SQLITE_RECURSIVE (recursive CTEs) only exists on newer SQLite builds.
if hasattr(sqlite3, "SQLITE_RECURSIVE"):
    _ALLOWED_ACTIONS.add(sqlite3.SQLITE_RECURSIVE)
_BLOCKED_FUNCTIONS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}


def _authorizer(action, arg1, arg2, dbname, source):
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _BLOCKED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def is_read_only(sql):
    """Cheap pre-check: a single SELECT/WITH statement. The real guard is the
    authorizer plus the read-only connection in run_query."""
    s = sql.strip().rstrip(";").strip()
    if not re.match(r"^(select|with)\b", s, flags=re.IGNORECASE):
        return False
    # sqlite3.complete_statement is True as soon as a full statement ends;
    # anything after a statement-ending ';' (outside quotes) is a second statement.
    for i, ch in enumerate(s):
        if ch == ";" and sqlite3.complete_statement(s[: i + 1]):
            return False
    return True


# ------------------------------------------------------------------ query
class QueryError(Exception):
    def __init__(self, message, timeout=False):
        super().__init__(message)
        self.timeout = timeout


def run_query(db_path, sql, max_rows=500, timeout_s=15):
    """Run one SELECT read-only with a time limit. -> (cols, rows, capped)."""
    conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
    conn.set_authorizer(_authorizer)
    deadline = time.time() + timeout_s
    # Returning non-zero from the progress handler aborts the query.
    conn.set_progress_handler(lambda: 1 if time.time() > deadline else 0, 10_000)
    try:
        cur = conn.execute(sql)
        cols = [c[0] for c in cur.description] if cur.description else []
        rows = cur.fetchmany(max_rows + 1) if max_rows else cur.fetchall()
        capped = bool(max_rows) and len(rows) > max_rows
        return cols, rows[:max_rows] if max_rows else rows, capped
    except sqlite3.Error as e:
        msg = str(e)
        if "interrupted" in msg:
            raise QueryError(
                f"The query took longer than {timeout_s} seconds and was stopped. "
                "Try a narrower question.", timeout=True) from e
        if "not authorized" in msg or "readonly" in msg:
            raise QueryError("Only read-only SELECT queries are allowed here.") from e
        raise QueryError(msg) from e
    finally:
        conn.close()


def answer(question, db_path, history=None, max_rows=500, timeout_s=15, llm=None):
    """Full pipeline. Returns a dict for the web app / CLI with: sql, explanation,
    cols, rows, capped, llm_ms, query_ms, repaired, error, cannot_answer."""
    schema = extract_schema(db_path)
    out = {"sql": None, "explanation": "", "repaired": False, "llm_ms": 0}
    error = None
    for attempt in range(2):
        t0 = time.time()
        sql, expl = generate_sql(question, schema, history, error=error, llm=llm)
        out["llm_ms"] += round((time.time() - t0) * 1000)
        if sql == CANNOT_ANSWER:
            out.update(cannot_answer=True, explanation=expl)
            return out
        out.update(sql=sql, explanation=expl or out["explanation"])
        if not is_read_only(sql):
            out["error"] = "Only read-only SELECT queries are allowed here."
            return out
        t1 = time.time()
        try:
            cols, rows, capped = run_query(db_path, sql, max_rows, timeout_s)
        except QueryError as e:
            # One repair round with the error sent back; not for timeouts or refusals.
            if attempt == 0 and not e.timeout and "read-only" not in str(e):
                error = {"sql": sql, "message": str(e)}
                out.update(repaired=True, first_error=str(e))
                continue
            out["error"] = str(e)
            return out
        out.update(cols=cols, rows=[list(r) for r in rows], capped=capped,
                   query_ms=round((time.time() - t1) * 1000))
        return out
    return out


# ---------------------------------------------------------------- grading
def _norm(v):
    if isinstance(v, float):
        return round(v, 6)
    return v


def results_match(gold_rows, got_rows):
    """Fair comparison for the benchmark: same rows (order kept), but column
    order doesn't matter and extra columns in either result are allowed as long
    as every column of the narrower result appears in the wider one.
    e.g. gold (height, n_tx) vs model (height) -> match."""
    if gold_rows is None or got_rows is None or len(gold_rows) != len(got_rows):
        return False
    if not gold_rows:
        return True
    gold_cols = [tuple(_norm(r[i]) for r in gold_rows) for i in range(len(gold_rows[0]))]
    got_cols = [tuple(_norm(r[i]) for r in got_rows) for i in range(len(got_rows[0]))]
    small, big = sorted((gold_cols, got_cols), key=len)
    pool = list(big)
    for col in small:
        if col in pool:
            pool.remove(col)
        else:
            return False
    return True
