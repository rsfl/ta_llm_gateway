#!/usr/bin/env python
"""Splunk scripted input: ship new rows from Bifrost's log store as JSON events.

Backends: SQLite (default, Splunk's own sqlite3) or PostgreSQL (the
bundled pg8000, pure Python).
Events go to stdout. Operational messages go to
$SPLUNK_HOME/var/log/splunk/ta_llmgateway.log, never to stderr.
"""
import configparser
import contextlib
import datetime
import heapq
import json
import logging
import logging.handlers
import os
import pathlib
import re
import sqlite3
import sys

APP_NAME = "TA-llmgateway"
APP_HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPLUNK_HOME = os.environ.get("SPLUNK_HOME") or os.path.abspath(os.path.join(APP_HOME, "..", "..", ".."))

sys.path.insert(0, os.path.join(APP_HOME, "bin", "lib"))  # pg8000 and its dependencies

STATE_FILE = os.path.join(SPLUNK_HOME, "var", "lib", "splunk", "modinputs", "ta_llmgateway", "bifrost_state.json")
LEGACY_CHECKPOINT_FILE = os.path.join(APP_HOME, "local", "bifrost_checkpoint.txt")  # 0.3.7 and older

# Bifrost can write a row after newer rows are already in the table (created_at may be
# the request start) and can fill in a "processing" row later. Every poll therefore
# re-reads this window and skips the ids it has already sent.
LOOKBACK = datetime.timedelta(minutes=10)
# A row still "processing" after this long is sent as it is.
MAX_HOLD = datetime.timedelta(minutes=5)
FIRST_RUN_HISTORY = datetime.timedelta(days=30)
ID_CHUNK = 500  # SQLite limits the number of bound parameters

JSON_COLUMNS = (
    "token_usage", "input_history", "responses_input_history", "output_message", "output_history",
    "responses_output", "params", "tool_calls", "selected_key", "metadata", "error_details",
)
# Never sent: raw copies of the traffic, binary or vector output, and the mapping that
# reverses Bifrost's own redaction.
DROPPED_COLUMNS = (
    "raw_request", "raw_response", "passthrough_request_body", "passthrough_response_body",
    "redaction_mapping", "embedding_output", "speech_output", "image_generation_output",
)

LOG = logging.getLogger("ta_llmgateway")


def setup_logger():
    LOG.setLevel(logging.INFO)
    try:
        handler = logging.handlers.RotatingFileHandler(
            os.path.join(SPLUNK_HOME, "var", "log", "splunk", "ta_llmgateway.log"),
            maxBytes=10 * 1024 * 1024, backupCount=5)
    except OSError:
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s pid=%(process)d %(message)s"))
    LOG.addHandler(handler)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def read_settings():
    """[bifrost] from ta_llmgateway_settings.conf, local over default."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.read([os.path.join(APP_HOME, d, "ta_llmgateway_settings.conf") for d in ("default", "local")],
                encoding="utf-8-sig")
    return dict(parser["bifrost"])


def read_pg_password(session_key):
    """PostgreSQL password from Splunk's encrypted credential store, or None."""
    if not session_key:
        return None
    from splunk import rest  # only available inside Splunk
    try:
        _, body = rest.simpleRequest(
            "/servicesNS/nobody/%s/storage/passwords/%s%%3Apg_password%%3A" % (APP_NAME, APP_NAME),
            sessionKey=session_key, getargs={"output_mode": "json"}, raiseAllErrors=True)
    except Exception as e:  # splunk.* exceptions share no useful base class
        LOG.warning("no stored PostgreSQL password (%s)", type(e).__name__)
        return None
    return json.loads(body)["entry"][0]["content"].get("clear_password")


# ---------------------------------------------------------------------------
# Timestamps and state
# ---------------------------------------------------------------------------
_TS = re.compile(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(?:\.(\d+))?\s*(Z|[+-]\d\d:?\d\d)?")


def parse_ts(value):
    """Datetime or text in any format Bifrost stores -> aware UTC datetime, or None."""
    if not isinstance(value, datetime.datetime):
        m = _TS.match(str(value or ""))
        if not m:
            return None
        day, clock, fraction, zone = m.groups()
        zone = "+0000" if zone in (None, "Z") else zone.replace(":", "")
        value = datetime.datetime.strptime(
            "%s %s.%s %s" % (day, clock, (fraction or "0")[:6], zone), "%Y-%m-%d %H:%M:%S.%f %z")
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def format_ts(value):
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def read_state():
    """floor: never read below this. cursor: newest created_at sent.
    seen: {id: created_at} already sent inside the window. held: ids still processing."""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        return {"floor": parse_ts(raw["floor"]), "cursor": parse_ts(raw["cursor"]),
                "seen": {k: parse_ts(v) for k, v in raw["seen"].items()}, "held": set(raw["held"])}
    except FileNotFoundError:
        pass
    floor = None
    if os.path.exists(LEGACY_CHECKPOINT_FILE):
        with open(LEGACY_CHECKPOINT_FILE, encoding="utf-8") as f:
            floor = parse_ts(f.read())
    floor = floor or datetime.datetime.now(datetime.timezone.utc) - FIRST_RUN_HISTORY
    return {"floor": floor, "cursor": floor, "seen": {}, "held": set()}


def write_state(state):
    cutoff = state["cursor"] - LOOKBACK
    raw = {"floor": format_ts(state["floor"]), "cursor": format_ts(state["cursor"]),
           "seen": {k: format_ts(v) for k, v in state["seen"].items() if v >= cutoff},
           "held": sorted(state["held"])}
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(raw, f)
    os.replace(tmp, STATE_FILE)


# ---------------------------------------------------------------------------
# Backends. Both return (connection, SQL placeholder, created_at lower bound).
# ---------------------------------------------------------------------------
def connect_sqlite(settings, lower):
    # Read only: never create, lock or change Bifrost's database.
    uri = pathlib.Path(settings["db_path"]).absolute().as_uri() + "?mode=ro"
    if not uri.startswith("file:///"):  # Windows share: SQLite accepts no host in the URI
        uri = "file:////" + uri[len("file://"):]
    # created_at is text and its format differs between Bifrost versions. Every format
    # starts with the date, so filter by date here and exactly in select_rows().
    return (sqlite3.connect(uri, uri=True, timeout=10), "?",
            (lower - datetime.timedelta(days=1)).strftime("%Y-%m-%d"))


def connect_postgres(settings, lower, session_key):
    import pg8000.dbapi
    password = read_pg_password(session_key) or settings.get("pg_password") or ""  # plain text: 0.3.7 and older
    # pg8000 uses TLS when the server offers it, without checking the certificate.
    conn = pg8000.dbapi.connect(
        host=settings["pg_host"], port=int(settings["pg_port"]), database=settings["pg_database"],
        user=settings["pg_user"], password=password, timeout=60, application_name=APP_NAME,
        startup_params={"client_encoding": "UTF8", "TimeZone": "UTC"})
    conn.cursor().execute("SET TRANSACTION READ ONLY")
    return conn, "%s", lower


def select_rows(conn, placeholder, lower_sql, lower, state, batch_size):
    """Oldest unsent rows as dicts. Rows still processing do not use up the batch."""
    cur = conn.cursor()
    # id and created_at only: cheap even when the rows hold very long prompts.
    cur.execute("SELECT id, created_at FROM logs WHERE created_at >= " + placeholder, (lower_sql,))
    candidates = ((parse_ts(created), row_id) for row_id, created in cur if row_id not in state["seen"])
    wanted = heapq.nsmallest(batch_size + len(state["held"]),
                             (c for c in candidates if c[0] and c[0] >= lower))
    for start in range(0, len(wanted), ID_CHUNK):
        ids = [row_id for _, row_id in wanted[start:start + ID_CHUNK]]
        cur.execute("SELECT * FROM logs WHERE id IN (%s)" % ",".join([placeholder] * len(ids)), ids)
        columns = [d[0] for d in cur.description]
        rows = {r["id"]: r for r in (dict(zip(columns, values)) for values in cur)}
        for row_id in ids:
            if row_id in rows:
                yield rows[row_id]


# ---------------------------------------------------------------------------
# Record flattening
# ---------------------------------------------------------------------------
def text_of(content):
    """Text of a message content: a string, or a list of content blocks."""
    if isinstance(content, list):
        return " ".join(c["text"] for c in content if isinstance(c, dict) and c.get("text"))
    return str(content or "")


def messages_in(value):
    return [m for m in value if isinstance(m, dict)] if isinstance(value, list) else []


def flatten_record(record):
    """One Bifrost row -> one flat event. Long text comes last."""
    record = {k: v for k, v in record.items() if v not in (None, "") and k not in DROPPED_COLUMNS}
    parsed = {}
    for column in JSON_COLUMNS:
        value = record.pop(column, None)
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                record[column] = value  # not JSON: keep the text
                continue
        parsed[column] = value

    for column in ("timestamp", "created_at"):
        ts = parse_ts(record.get(column))
        if ts:
            record[column] = format_ts(ts)
    record["gateway"] = "bifrost"

    usage = parsed["token_usage"] if isinstance(parsed.get("token_usage"), dict) else {}
    for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
        record[name] = usage.get(name) or record.get(name) or 0

    if isinstance(parsed.get("selected_key"), dict):
        record.setdefault("selected_key_id", parsed["selected_key"].get("id"))
        record.setdefault("selected_key_name", parsed["selected_key"].get("name"))

    details = parsed.get("error_details")
    if details:
        error = details.get("error") if isinstance(details, dict) else None
        record["error_message"] = (error.get("message") if isinstance(error, dict) else None) or json.dumps(details)
        record["error_details"] = details
    if parsed.get("metadata"):
        record["metadata"] = parsed["metadata"]

    # Chat Completions and Responses API traffic are stored in different columns.
    inputs = messages_in(parsed.get("input_history")) or messages_in(parsed.get("responses_input_history"))
    outputs = (messages_in([parsed.get("output_message")]) or messages_in(parsed.get("output_history"))
               or messages_in(parsed.get("responses_output")))

    params = parsed.get("params") if isinstance(parsed.get("params"), dict) else {}
    systems = [text_of(m.get("content")) for m in inputs if m.get("role") in ("system", "developer")]
    users = [text_of(m.get("content")) for m in inputs if m.get("role") == "user"]
    answers = [text_of(m.get("content")) for m in outputs if m.get("role") == "assistant"]
    tool_calls = (next((m["tool_calls"] for m in outputs if m.get("tool_calls")), None)
                  or [m for m in outputs if str(m.get("type", "")).endswith("_call")]
                  or parsed.get("tool_calls"))

    if tool_calls:
        record["tool_calls"] = json.dumps(tool_calls, ensure_ascii=False)
    record["system_prompt"] = next(filter(None, systems), "") or text_of(params.get("instructions"))
    # Every request repeats the whole conversation, so the newest user message is the prompt.
    record["input_prompt"] = next(filter(None, reversed(users)), "")
    record["output_text"] = next(filter(None, answers), "")
    return {k: v for k, v in record.items() if v not in (None, "")}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def emit(rows, state, out):
    """Write rows as events and advance state. Returns the number of events."""
    count = 0
    held = set()
    now = datetime.datetime.now(datetime.timezone.utc)
    for row in rows:
        row_id, created = row["id"], parse_ts(row["created_at"])
        if row.get("status") == "processing" and now - created < MAX_HOLD:
            held.add(row_id)
            continue
        try:
            line = json.dumps(flatten_record(row), default=str, ensure_ascii=False)
        except Exception:
            LOG.exception("skipped record id=%s", row_id)
        else:
            out.write(line + "\n")
            count += 1
        state["seen"][row_id] = created
        state["cursor"] = max(state["cursor"], created)
    state["held"] = held
    return count


def run(session_key):
    settings = read_settings()
    state = read_state()
    lower = max(state["floor"], state["cursor"] - LOOKBACK)
    if settings.get("pg_host"):
        backend = "PostgreSQL %s:%s/%s" % (settings["pg_host"], settings["pg_port"], settings["pg_database"])
        conn, placeholder, lower_sql = connect_postgres(settings, lower, session_key)
    elif settings.get("db_path"):
        backend = "SQLite %s" % settings["db_path"]
        conn, placeholder, lower_sql = connect_sqlite(settings, lower)
    else:
        LOG.error("no db_path or pg_host configured: open the TA LLM Gateway setup page")
        return
    with contextlib.closing(conn):
        rows = select_rows(conn, placeholder, lower_sql, lower, state, int(settings["batch_size"]))
        try:
            count = emit(rows, state, sys.stdout)
        finally:  # rows already sent must not be sent again if a later one fails
            sys.stdout.flush()
            write_state(state)
    LOG.info("backend=\"%s\" events=%d held=%d", backend, count, len(state["held"]))


def main():
    setup_logger()
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        # passAuth in inputs.conf sends a session key on stdin
        run("" if sys.stdin.isatty() else sys.stdin.readline().strip())
    except Exception:
        LOG.exception("poll failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
