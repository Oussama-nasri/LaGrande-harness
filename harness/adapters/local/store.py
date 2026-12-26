"""The store as one SQLite file. DynamoDB replaces it in phase 3."""
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import astuple

from ...core.models import Code, Event, Feedback, Request
from ...core.states import State
from ...ports import Conflict

_SCHEMA = """
create table if not exists requests (id text primary key, state text, version int, created real, updated real, data text, closed int);
create table if not exists feedback (id text primary key, message_id text, player_id text, text text, at real);
create table if not exists events (n integer primary key, request_id text, at real, kind text, name text, detail text, tokens_in int, tokens_out int, cost_micro int);
create table if not exists effects (key text primary key, lease real, done int, fails int, result text);
create table if not exists codes (code text primary key, request_id text, action text, version int, spec_hash text, used int default 0);
create table if not exists spend (budget text primary key, amount int);
create table if not exists switch (id int primary key, stopped int);
"""


class SqliteStore:
    def __init__(self, path):
        self.path = str(path)
        with self._tx() as db:
            for statement in _SCHEMA.split(";"):
                db.execute(statement)

    @contextmanager
    def _tx(self):
        """One transaction that locks out other writers from its first read."""
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            # Survives a crash of the program, though not a power cut.
            db.execute("pragma synchronous=off")
            # Deleted feedback is overwritten, not just unlinked.
            db.execute("pragma secure_delete=on")
            db.execute("begin immediate")
            try:
                yield db
            except BaseException:
                db.execute("rollback")
                raise
            db.execute("commit")
        finally:
            db.close()

    # ---------- requests ----------

    def create(self, req, feedback, event, limit, since, max_waiting):
        with self._tx() as db:
            if db.execute("select 1 from requests where id=?", (req.id,)).fetchone():
                return "repeat"
            n, = db.execute("select count(*) from feedback where player_id=? and at>?", (feedback.player_id, since)).fetchone()
            if n >= limit:
                return "limited"
            n, = db.execute("select count(*) from requests where state=? and closed=0", (State.RECEIVED,)).fetchone()
            if n >= max_waiting:
                return "full"
            db.execute("insert into requests values (?,?,?,?,?,?,?)",
                       (req.id, req.state, req.version, req.created, req.updated, json.dumps(req.data), int(req.closed)))
            db.execute("insert into feedback values (?,?,?,?,?)",
                       (req.id, feedback.message_id, feedback.player_id, feedback.text, req.created))
            self._log(db, event)
            return "created"

    @staticmethod
    def _request(row):
        return Request(row[0], State(row[1]), row[2], row[3], row[4], json.loads(row[5]), bool(row[6]))

    def get(self, request_id):
        with self._tx() as db:
            row = db.execute("select * from requests where id=?", (request_id,)).fetchone()
        if not row:
            raise KeyError(request_id)
        return self._request(row)

    def all(self):
        with self._tx() as db:
            return [self._request(r) for r in db.execute("select * from requests order by created, id")]

    def unfinished(self):
        return [r for r in self.all() if not r.closed]

    def save(self, req, expected, events, use_code=None):
        with self._tx() as db:
            if use_code and not db.execute("update codes set used=1 where code=? and used=0", (use_code,)).rowcount:
                raise Conflict
            changed = db.execute(
                "update requests set state=?, version=?, updated=?, data=?, closed=? where id=? and version=?",
                (req.state, req.version, req.updated, json.dumps(req.data), int(req.closed), req.id, expected)).rowcount
            if not changed:
                raise Conflict
            for event in events:
                self._log(db, event)

    # ---------- feedback ----------

    def feedback(self, request_id):
        with self._tx() as db:
            row = db.execute("select message_id, player_id, text from feedback where id=? and text is not null", (request_id,)).fetchone()
        return Feedback(*row) if row else None

    def purge_feedback(self, before):
        """Deletes the words and the player ID; the request itself stays."""
        with self._tx() as db:
            return db.execute("update feedback set text=null, player_id=null, message_id=null where at<? and text is not null", (before,)).rowcount

    # ---------- steps that touch the outside world ----------

    def claim(self, key, now, lease):
        with self._tx() as db:
            row = db.execute("select lease, done, result from effects where key=?", (key,)).fetchone()
            if not row:
                db.execute("insert into effects values (?,?,0,0,null)", (key, now + lease))
                return "first", None
            if row[1]:
                return "done", json.loads(row[2])
            if row[0] > now:
                return "busy", None
            db.execute("update effects set lease=? where key=?", (now + lease, key))
            return "again", None

    def finish(self, key, result, event):
        with self._tx() as db:
            if db.execute("update effects set done=1, result=? where key=? and done=0", (json.dumps(result), key)).rowcount:
                self._log(db, event)
            return json.loads(db.execute("select result from effects where key=?", (key,)).fetchone()[0])

    def fail(self, key, event):
        with self._tx() as db:
            db.execute("update effects set lease=0, fails=fails+1 where key=?", (key,))
            self._log(db, event)
            return db.execute("select fails from effects where key=?", (key,)).fetchone()[0]

    def release(self, key):
        with self._tx() as db:
            db.execute("update effects set lease=0 where key=? and done=0", (key,))

    # ---------- buttons ----------

    def add_codes(self, codes):
        with self._tx() as db:
            for c in codes:
                db.execute("insert into codes values (?,?,?,?,?,0)", astuple(c))

    def code(self, code):
        with self._tx() as db:
            row = db.execute("select code, request_id, action, version, spec_hash from codes where code=? and used=0", (code,)).fetchone()
        return Code(*row) if row else None

    # ---------- budgets and the kill switch ----------

    def reserve(self, budget, amount, cap):
        with self._tx() as db:
            db.execute("insert or ignore into spend values (?,0)", (budget,))
            return bool(db.execute("update spend set amount=amount+? where budget=? and amount+?<=?", (amount, budget, amount, cap)).rowcount)

    def settle(self, budget, amount):
        with self._tx() as db:
            db.execute("update spend set amount=amount+? where budget=?", (amount, budget))

    def spent(self, budget):
        with self._tx() as db:
            row = db.execute("select amount from spend where budget=?", (budget,)).fetchone()
        return row[0] if row else 0

    def stopped(self):
        with self._tx() as db:
            row = db.execute("select stopped from switch where id=1").fetchone()
        return bool(row and row[0])

    def set_stopped(self, value):
        with self._tx() as db:
            db.execute("insert or replace into switch values (1,?)", (int(value),))

    # ---------- trace ----------

    @staticmethod
    def _log(db, e: Event):
        db.execute("insert into events (request_id, at, kind, name, detail, tokens_in, tokens_out, cost_micro) values (?,?,?,?,?,?,?,?)",
                   (e.request_id, e.at, e.kind, e.name, json.dumps(e.detail), e.tokens_in, e.tokens_out, e.cost_micro))

    def log(self, event):
        with self._tx() as db:
            self._log(db, event)

    def trace(self, request_id):
        with self._tx() as db:
            rows = db.execute("select request_id, at, kind, name, detail, tokens_in, tokens_out, cost_micro from events where request_id=? order by n", (request_id,)).fetchall()
        return [Event(*r[:4], json.loads(r[4]), *r[5:]) for r in rows]
