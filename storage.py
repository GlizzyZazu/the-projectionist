import sqlite3
from contextlib import closing
from pathlib import Path

DB = Path(__file__).with_name("reel.sqlite3")


def channel(guild, value=None):
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS settings (guild INTEGER PRIMARY KEY, channel INTEGER NOT NULL)")
        if value is not None:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (guild, value))
        row = db.execute("SELECT channel FROM settings WHERE guild=?", (guild,)).fetchone()
        return row[0] if row else None


def poll(guild):
    import json
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS polls (guild INTEGER PRIMARY KEY, data TEXT)")
        row = db.execute("SELECT data FROM polls WHERE guild=?", (guild,)).fetchone()
        return json.loads(row[0]) if row else None


def save_poll(guild, data):
    import json
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS polls (guild INTEGER PRIMARY KEY, data TEXT)")
        if data is None:
            db.execute("DELETE FROM polls WHERE guild=?", (guild,))
        else:
            db.execute("INSERT OR REPLACE INTO polls VALUES (?,?)", (guild, json.dumps(data)))
