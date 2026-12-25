"""A small database layer that runs the same SQL on SQLite and PostgreSQL."""

import json
import logging
import sqlite3
import threading

logger = logging.getLogger("db")

SQLITE_PREFIX = "sqlite:///"
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY, tenant TEXT, ndr_id TEXT, awb TEXT, brand TEXT, reason_code TEXT, language TEXT,
        state TEXT, outcome TEXT, pending TEXT, customer_name TEXT, phone_hash TEXT, amount INTEGER,
        decision_number INTEGER, unclear_count INTEGER, reminder_at TEXT, resolved_at TEXT,
        created_at TEXT, updated_at TEXT, attempted_at TEXT, UNIQUE (tenant, ndr_id))""",
    """CREATE TABLE IF NOT EXISTS messages (
        conversation_id TEXT, sequence INTEGER, sender TEXT, text TEXT, at TEXT,
        PRIMARY KEY (conversation_id, sequence))""",
    """CREATE TABLE IF NOT EXISTS events (
        conversation_id TEXT, sequence INTEGER, kind TEXT, detail TEXT, at TEXT,
        PRIMARY KEY (conversation_id, sequence))""",
    """CREATE TABLE IF NOT EXISTS tms_writes (
        idempotency_key TEXT PRIMARY KEY, conversation_id TEXT, kind TEXT, payload TEXT, status TEXT,
        created_at TEXT, updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS opt_outs (phone_hash TEXT PRIMARY KEY, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS tenant_keys (tenant TEXT PRIMARY KEY, api_key TEXT, updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS llm_calls (
        id TEXT PRIMARY KEY, conversation_id TEXT, intent TEXT, input_tokens INTEGER, output_tokens INTEGER,
        cost_usd REAL, at TEXT)""",
)


def _connect_sqlite(path):
    """Open SQLite in autocommit, usable from several threads because our lock guards it."""
    connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    connection.row_factory = sqlite3.Row
    return connection


def _connect_postgresql(url):
    """Open PostgreSQL in autocommit. The import is here so that SQLite users need no extra package."""
    import psycopg
    from psycopg.rows import dict_row

    # The keepalives let a dead connection be noticed within a minute.
    return psycopg.connect(url, autocommit=True, row_factory=dict_row, connect_timeout=10, keepalives=1,
                           keepalives_idle=30, keepalives_interval=10, keepalives_count=3)


def _connection_errors():
    """Return the errors that mean the PostgreSQL connection is gone."""
    import psycopg

    return (psycopg.OperationalError, psycopg.InterfaceError)


def insert(database, table, values):
    """Insert one row. Table and column names come from our code, never from a customer."""
    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    sql = "INSERT INTO " + table + " (" + columns + ") VALUES (" + placeholders + ")"
    database.execute(sql, tuple(values.values()))


def append_numbered(database, table, conversation_id, values):
    """Add a message or an event with the next number, so that the order is never in doubt."""
    count = database.one("SELECT COUNT(*) AS total FROM " + table + " WHERE conversation_id = ?", (conversation_id,))
    insert(database, table, dict(values, conversation_id=conversation_id, sequence=count["total"] + 1))


def conversation_view(database, row, pending):
    """Return one conversation for the desk, with messages and events in the order they happened."""
    view = {key: row[key] for key in ("id", "awb", "ndr_id", "brand", "reason_code", "language", "state", "outcome")}
    view["pending"] = pending
    conversation_id = row["id"]
    messages = database.query(
        "SELECT sender, text, at FROM messages WHERE conversation_id = ? ORDER BY sequence", (conversation_id,))
    events = database.query(
        "SELECT kind, detail, at FROM events WHERE conversation_id = ? ORDER BY sequence", (conversation_id,))
    view["messages"], view["events"] = messages, events
    return view


def update_conversation(database, conversation_id, fields):
    """Save changed columns of one conversation."""
    assignments = ", ".join(column + " = ?" for column in fields)
    values = tuple(fields.values()) + (conversation_id,)
    database.execute("UPDATE conversations SET " + assignments + " WHERE id = ?", values)


def find_conversation(database, tenant, ndr_id):
    """Return the id of the conversation of one NDR, or None."""
    return database.one("SELECT id FROM conversations WHERE tenant = ? AND ndr_id = ?", (tenant, ndr_id))


def agent_messages(database, conversation_id):
    """Return what the agent already sent in one conversation."""
    return database.query(
        "SELECT text FROM messages WHERE conversation_id = ? AND sender = 'agent' ORDER BY sequence",
        (conversation_id,))


def last_message(database, conversation_id):
    """Return the sender and time of the latest message, or None."""
    return database.one(
        "SELECT sender, at FROM messages WHERE conversation_id = ? ORDER BY sequence DESC LIMIT 1",
        (conversation_id,))


def silent_conversations(database, before):
    """Return the ids of the waiting conversations whose latest message is ours, sent at or before `before`."""
    rows = database.query(
        "SELECT conversations.id FROM conversations JOIN messages ON messages.conversation_id = conversations.id "
        "WHERE conversations.state IN ('open', 'awaiting_confirmation') "
        "AND messages.sequence = (SELECT MAX(sequence) FROM messages WHERE conversation_id = conversations.id) "
        "AND messages.sender = 'agent' AND messages.at <= ?", (before,))
    return [row["id"] for row in rows]


def pending_text(stored, action):
    """Return the pending action as text. Its Idempotency-Key stays only while the action stays the same."""
    before = json.loads(stored or "null") or {}
    key = before.pop("key", None)
    action = {name: value for name, value in action.items() if name != "key"}
    # "confirm_open" says what we asked last. It is not part of what the customer chose.
    before.pop("confirm_open", None)
    chosen = {name: value for name, value in action.items() if name != "confirm_open"}
    if key and chosen == before:
        action["key"] = key
    return json.dumps(action)


def only_sent(stored):
    """Keep a pending action only when its key may be at the TMS, so the same choice reuses that key."""
    action = json.loads(stored or "null")
    if action and "key" in action:
        return stored
    return None


def save_tenant_key(database, tenant, api_key, moment):
    """Remember the newest API key of a tenant, so that writes still work after a restart."""
    database.execute(
        "INSERT INTO tenant_keys (tenant, api_key, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT (tenant) DO UPDATE SET api_key = excluded.api_key, updated_at = excluded.updated_at",
        (tenant, api_key, moment))


def tenant_key(database, tenant):
    """Return the stored API key of a tenant, or None."""
    row = database.one("SELECT api_key FROM tenant_keys WHERE tenant = ?", (tenant,))
    return row["api_key"] if row else None


def add_write(database, key, conversation_id, kind, payload, moment):
    """Record a TMS write as pending, before the call is made. A new try makes its row pending again."""
    database.execute(
        "INSERT INTO tms_writes (idempotency_key, conversation_id, kind, payload, status, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 'pending', ?, ?) ON CONFLICT (idempotency_key) "
        "DO UPDATE SET status = 'pending', updated_at = excluded.updated_at WHERE tms_writes.status <> 'done'",
        (key, conversation_id, kind, payload, moment, moment))


def unsent_opt_outs(database):
    """Return the opt-outs that the TMS has not accepted yet and has not refused for good."""
    return database.query(
        "SELECT idempotency_key, conversation_id FROM tms_writes "
        "WHERE kind = 'opt_out' AND status NOT IN ('done', 'refused')")


def stale_writes(database, before):
    """Return the other writes that are still pending since before this moment."""
    return database.query(
        "SELECT idempotency_key, conversation_id, updated_at FROM tms_writes "
        "WHERE kind <> 'opt_out' AND status = 'pending' AND updated_at < ?", (before,))


def asked_again(database, conversation_id, since):
    """Tell whether we asked the customer to confirm something after this moment."""
    sql = ("SELECT sequence FROM events WHERE conversation_id = ? AND at > ? AND kind = 'AGENT_MESSAGE' AND detail IN "
           "('confirm_reattempt', 'date_alternative', 'confirm_address', 'confirm_prepaid', 'confirm_rto')")
    return database.one(sql, (conversation_id, since)) is not None


def has_write(database, conversation_id, kind):
    """Tell whether a conversation has a write of this kind, sent or not."""
    sql = "SELECT idempotency_key FROM tms_writes WHERE conversation_id = ? AND kind = ?"
    return database.one(sql, (conversation_id, kind)) is not None


def write_status(database, key):
    """Return the status of a write, or None when there is no row for this key."""
    row = database.one("SELECT status FROM tms_writes WHERE idempotency_key = ?", (key,))
    return row["status"] if row else None


def set_write_status(database, key, status, moment):
    """Mark a TMS write as done or failed."""
    database.execute("UPDATE tms_writes SET status = ?, updated_at = ? WHERE idempotency_key = ?",
                     (status, moment, key))


def is_opted_out(database, phone_hash):
    """Tell whether this phone asked us to stop, in this or any other conversation."""
    if not phone_hash:
        return False  # No phone, so there is nothing that another conversation could share.
    return database.one("SELECT phone_hash FROM opt_outs WHERE phone_hash = ?", (phone_hash,)) is not None


def add_opt_out(database, phone_hash, moment):
    """Remember a phone that asked us to stop. Saying it twice is fine."""
    if not phone_hash:
        return
    database.execute(
        "INSERT INTO opt_outs (phone_hash, created_at) VALUES (?, ?) ON CONFLICT (phone_hash) DO NOTHING",
        (phone_hash, moment))


def newest_conversations(database, wanted, limit):
    """Return the desk list, newest first, filtered by the columns that have a value."""
    conditions = [column + " = ?" for column, value in wanted.items() if value is not None]
    parameters = [value for value in wanted.values() if value is not None]
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    sql = ("SELECT id, tenant, awb, brand, reason_code, language, state, outcome, customer_name, created_at, updated_at "
           "FROM conversations" + where + " ORDER BY created_at DESC, id DESC LIMIT ?")
    return database.query(sql, tuple(parameters) + (limit,))


class Database:
    """One connection and one lock, which is enough for one process and easy to explain."""

    def __init__(self, url):
        """Connect to "sqlite:///..." or "postgresql://..."."""
        self._url = url
        self._lock = threading.Lock()
        self._is_postgresql = url.startswith("postgresql://")
        if self._is_postgresql:
            self._connection = _connect_postgresql(url)
        elif url.startswith(SQLITE_PREFIX):
            self._connection = _connect_sqlite(url[len(SQLITE_PREFIX):])
        else:
            # The URL can hold a password, so it is not repeated in the message.
            raise ValueError("the database URL must start with sqlite:/// or postgresql://")

    def create_schema(self):
        """Create the tables that are missing, so it is safe to call at every start."""
        for statement in SCHEMA:
            self.execute(statement)
        self._add_missing_column("conversations", "attempted_at")

    def _add_missing_column(self, table, column):
        """Add a text column to a table that an older version of this code created."""
        try:
            self.query("SELECT " + column + " FROM " + table + " LIMIT 1")
        except Exception:  # SQLite and PostgreSQL raise different types for an unknown column.
            self.execute("ALTER TABLE " + table + " ADD COLUMN " + column + " TEXT")

    def _translate(self, sql):
        """Turn the ? placeholders into the ones of PostgreSQL."""
        if self._is_postgresql:
            return sql.replace("?", "%s")
        return sql

    def _reopen(self):
        """Replace the PostgreSQL connection. The URL holds a password, so it is not logged."""
        self._connection.close()
        self._connection = _connect_postgresql(self._url)
        logger.warning("database connection reopened")

    def _run(self, sql, parameters, read):
        """Run one statement inside the lock and return what `read` takes from its cursor.

        On PostgreSQL a lost connection is reopened and the statement runs once more. When the connection
        died after the server had applied the statement, it runs twice. For this pilot that is accepted:
        the second run can at worst double a row, or be refused by a primary key and raise. A TMS write
        cannot double, because the TMS dedupes on the Idempotency-Key.
        """
        with self._lock:
            sql = self._translate(sql)
            if not self._is_postgresql:
                return read(self._connection.execute(sql, parameters))
            if self._connection.closed or self._connection.broken:
                self._reopen()
            try:
                return read(self._connection.execute(sql, parameters))
            except _connection_errors():
                self._reopen()
                return read(self._connection.execute(sql, parameters))

    def execute(self, sql, parameters=()):
        """Run a statement and return the number of rows it changed."""
        return self._run(sql, parameters, lambda cursor: cursor.rowcount)

    def query(self, sql, parameters=()):
        """Return all rows of a query as dicts."""
        return self._run(sql, parameters, lambda cursor: [dict(row) for row in cursor.fetchall()])

    def one(self, sql, parameters=()):
        """Return the first row of a query, or None."""
        rows = self.query(sql, parameters)
        if rows:
            return rows[0]
        return None
