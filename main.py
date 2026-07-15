"""Polling entry point.

Run:
    export ANTHROPIC_API_KEY=...
    python main.py

Every 60s it looks for unread threads where the assistant is in To/Cc and
hands each to the agent. Threads are deduped via SQLite so the same message
isn't processed twice. A `pause-assistant` Gmail label, if applied to a
thread, makes the agent skip it (kill switch).
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
import traceback
from datetime import datetime, timezone

import agent
import gmail_tools

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "state.sqlite3")
POLL_INTERVAL_S = int(os.environ.get("POLL_INTERVAL_S", "60"))
PAUSE_LABEL = os.environ.get("PAUSE_LABEL", "pause-assistant")


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS processed (
            thread_id TEXT NOT NULL,
            last_message_id TEXT NOT NULL,
            processed_at TEXT NOT NULL,
            PRIMARY KEY (thread_id, last_message_id)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS audit (
            ts TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            tool TEXT NOT NULL,
            input_json TEXT NOT NULL,
            result_json TEXT NOT NULL
        )"""
    )
    return conn


def _already_processed(conn: sqlite3.Connection, thread_id: str, msg_id: str) -> bool:
    cur = conn.execute(
        "SELECT 1 FROM processed WHERE thread_id=? AND last_message_id=?",
        (thread_id, msg_id),
    )
    return cur.fetchone() is not None


def _mark_processed(conn: sqlite3.Connection, thread_id: str, msg_id: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO processed VALUES (?, ?, ?)",
        (thread_id, msg_id, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


def _audit(conn: sqlite3.Connection):
    def log(thread_id: str, tool: str, inp: dict, result: dict) -> None:
        conn.execute(
            "INSERT INTO audit VALUES (?, ?, ?, ?, ?)",
            (
                datetime.now(timezone.utc).isoformat(),
                thread_id,
                tool,
                json.dumps(inp, default=str)[:4000],
                json.dumps(result, default=str)[:4000],
            ),
        )
        conn.commit()

    return log


def _latest_external_msg_id(thread: dict, assistant_email: str) -> str | None:
    for m in reversed(thread["messages"]):
        if assistant_email.lower() not in m["from"].lower():
            return m["id"]
    return None


def poll_once(conn: sqlite3.Connection) -> None:
    threads = gmail_tools.find_threads_addressed_to(agent.ASSISTANT_EMAIL)
    if not threads:
        return
    print(f"[{datetime.now().isoformat(timespec='seconds')}] {len(threads)} candidate thread(s)")
    audit = _audit(conn)
    for t in threads:
        tid = t["id"]
        try:
            if gmail_tools.has_label(tid, PAUSE_LABEL):
                print(f"  - {tid}: paused by label, skipping")
                continue
            full = gmail_tools.get_thread(tid)
            msg_id = _latest_external_msg_id(full, agent.ASSISTANT_EMAIL)
            if msg_id is None:
                continue
            if _already_processed(conn, tid, msg_id):
                continue
            print(f"  - {tid}: handing to agent (last msg {msg_id})")
            summary = agent.run_agent(tid, audit)
            print(f"    -> {summary['status']} ({len(summary['actions'])} tool call(s))")
            _mark_processed(conn, tid, msg_id)
        except Exception:
            print(f"  ! error on {tid}:", file=sys.stderr)
            traceback.print_exc()


def main() -> None:
    if "ANTHROPIC_API_KEY" not in os.environ:
        raise SystemExit("Set ANTHROPIC_API_KEY first.")
    conn = _db()
    print(
        f"Assistant {agent.ASSISTANT_EMAIL} polling every {POLL_INTERVAL_S}s. "
        f"Apply label '{PAUSE_LABEL}' to any thread to pause."
    )
    while True:
        try:
            poll_once(conn)
        except Exception:
            traceback.print_exc()
        time.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    main()
