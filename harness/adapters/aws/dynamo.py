"""The store as one DynamoDB table. Same promises as the SQLite one, and it
must pass the same tests.

DynamoDB has no locks. Each write that depends on what was read says so in a
condition, and is tried again if someone else came first. All reads are
consistent, so a caller always sees the last write.

Kinds of item, by partition key:
  REQ       one per request, sorted by id
  FB        the player's words and id; FBAT lists them by date for deletion
  EV#<id>   the trace of one request
  FX#<key>  a step that touches the outside world
  CODE#, SPEND#, LIMIT#, COUNT, SWITCH
"""
import hashlib
import json
import secrets
import threading
import time
from dataclasses import astuple

from ...core.models import Code, Event, Feedback, Request
from ...core.states import State
from ...ports import Conflict

DAY = 86400
#: DynamoDB deletes what is past this by itself, a backstop behind
#: `purge_feedback`. It can run a few days late.
KEEP_WORDS, KEEP_CODES, KEEP_LIMITS = 90 * DAY, 400 * DAY, 2 * DAY
TRIES = 40


def _n(value) -> dict:
    return {"N": repr(value)}


def _s(value: str) -> dict:
    return {"S": value}


def _key(pk: str, sk: str = "-") -> dict:
    return {"pk": _s(pk), "sk": _s(sk)}


class DynamoStore:
    def __init__(self, client, table: str):
        self.db, self.table = client, table
        self._last, self._lock = 0, threading.Lock()

    # ---------- plumbing ----------

    def _get(self, pk, sk="-"):
        return self.db.get_item(TableName=self.table, Key=_key(pk, sk), ConsistentRead=True).get("Item")

    def _query(self, pk, below=None):
        ask = {"TableName": self.table, "ConsistentRead": True, "KeyConditionExpression": "pk=:p",
               "ExpressionAttributeValues": {":p": _s(pk)}}
        if below is not None:
            ask["KeyConditionExpression"] += " and sk<:b"
            ask["ExpressionAttributeValues"][":b"] = _s(below)
        while True:
            page = self.db.query(**ask)
            yield from page["Items"]
            if "LastEvaluatedKey" not in page:
                return
            ask["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def _put(self, item, condition=None):
        return {"Put": {"TableName": self.table, "Item": item, **({"ConditionExpression": condition} if condition else {})}}

    def _update(self, pk, sk, change, condition=None, **values):
        return {"TableName": self.table, "Key": _key(pk, sk), "UpdateExpression": change,
                "ExpressionAttributeValues": {f":{k}": v for k, v in values.items()},
                **({"ConditionExpression": condition} if condition else {})}

    def _write(self, *items) -> list[int] | None:
        """All of it or none. Returns None, or which conditions did not hold
        (none of them if it only collided with another write)."""
        try:
            self.db.transact_write_items(TransactItems=list(items))
        except self.db.exceptions.TransactionCanceledException as e:
            codes = [r.get("Code") for r in e.response["CancellationReasons"]]
            if set(codes) - {"None", None, "ConditionalCheckFailed", "TransactionConflict"}:
                raise
            return [i for i, c in enumerate(codes) if c == "ConditionalCheckFailed"]
        except self.db.exceptions.TransactionInProgressException:
            return []
        return None

    def _one(self, **update) -> bool:
        """A single conditional update. False if its condition did not hold."""
        for n in range(TRIES):
            try:
                self.db.update_item(**update)
                return True
            except self.db.exceptions.ConditionalCheckFailedException:
                return False
            except self.db.exceptions.TransactionConflictException:
                self._pause(n)
        raise TimeoutError("the table is too busy")

    @staticmethod
    def _pause(n):
        time.sleep(secrets.randbelow(10 + 10 * min(n, 10)) / 1000)

    def _tries(self):
        for n in range(TRIES):
            yield n
            self._pause(n)
        raise TimeoutError("the table is too busy")

    # ---------- requests ----------

    def _request_item(self, req):
        return {**_key("REQ", req.id), "state": _s(req.state), "version": _n(req.version), "created": _n(req.created),
                "updated": _n(req.updated), "data": _s(json.dumps(req.data)), "closed": {"BOOL": req.closed}}

    @staticmethod
    def _request(i):
        return Request(i["sk"]["S"], State(i["state"]["S"]), int(i["version"]["N"]), float(i["created"]["N"]),
                       float(i["updated"]["N"]), json.loads(i["data"]["S"]), i["closed"]["BOOL"])

    @staticmethod
    def _waits(req) -> bool:
        return req.state == State.RECEIVED and not req.closed

    def create(self, req, feedback, event, limit, since, max_waiting):
        # The day's count of a player outlives nothing: a hash, gone in two days.
        who = "LIMIT#" + hashlib.sha256(feedback.player_id.encode()).hexdigest()
        for _ in self._tries():
            if self._get("REQ", req.id):
                return "repeat"
            seen = self._get(who)
            times = [t["N"] for t in seen["times"]["L"] if float(t["N"]) > since] if seen else []
            if len(times) >= limit:
                return "limited"
            waiting = self._get("COUNT")
            if waiting and int(waiting["n"]["N"]) >= max_waiting:
                return "full"
            turn = int(seen["turn"]["N"]) if seen else 0
            failed = self._write(
                self._put(self._request_item(req), "attribute_not_exists(pk)"),
                self._put({**_key("FB", req.id), "message_id": _s(feedback.message_id), "player_id": _s(feedback.player_id),
                           "text": _s(feedback.text), "gone": _n(int(req.created) + KEEP_WORDS)}),
                self._put({**_key("FBAT", self._dated(req.created, req.id)), "id": _s(req.id), "gone": _n(int(req.created) + KEEP_WORDS)}),
                {"Update": self._update(who, "-", "set times=:t, turn=:next, gone=:g", "attribute_not_exists(pk) or turn=:turn",
                                        t={"L": [{"N": t} for t in times] + [_n(req.created)]}, next=_n(turn + 1), turn=_n(turn),
                                        g=_n(int(req.created) + KEEP_LIMITS))},
                {"Update": self._update("COUNT", "-", "add n :one", "attribute_not_exists(n) or n<:max", one=_n(1), max=_n(max_waiting))},
                self._put(self._event_item(event)))
            if failed is None:
                return "created"

    def get(self, request_id):
        item = self._get("REQ", request_id)
        if not item:
            raise KeyError(request_id)
        return self._request(item)

    def all(self):
        return sorted(map(self._request, self._query("REQ")), key=lambda r: (r.created, r.id))

    def unfinished(self):
        return [r for r in self.all() if not r.closed]

    def save(self, req, expected, events, use_code=None):
        for _ in self._tries():
            old = self.get(req.id)
            if old.version != expected:
                raise Conflict
            new = self._request_item(req)
            items = [{"Put": {"TableName": self.table, "Item": new, "ConditionExpression": "version=:v",
                              "ExpressionAttributeValues": {":v": _n(expected)}}}]
            if use_code:
                items.append({"Update": self._update("CODE#" + use_code, "-", "set used=:yes", "used=:no",
                                                     yes={"BOOL": True}, no={"BOOL": False})})
            if step := self._waits(req) - self._waits(old):
                items.append({"Update": self._update("COUNT", "-", "add n :step", step=_n(step))})
            failed = self._write(*items, *(self._put(self._event_item(e)) for e in events))
            if failed is None:
                return
            if failed:
                raise Conflict

    # ---------- feedback ----------

    @staticmethod
    def _dated(at, request_id=""):
        return f"{at:020.6f}#{request_id}"

    def feedback(self, request_id):
        i = self._get("FB", request_id)
        return Feedback(i["message_id"]["S"], i["player_id"]["S"], i["text"]["S"]) if i else None

    def purge_feedback(self, before):
        """Deletes the words and the player ID; the request itself stays."""
        n = 0
        for i in list(self._query("FBAT", below=self._dated(before))):
            # The words first: a crash in between leaves the date, so the next
            # run finds them again.
            self.db.delete_item(TableName=self.table, Key=_key("FB", i["id"]["S"]))
            self.db.delete_item(TableName=self.table, Key=_key("FBAT", i["sk"]["S"]))
            n += 1
        return n

    # ---------- steps that touch the outside world ----------

    def claim(self, key, now, lease):
        pk = "FX#" + key
        for _ in self._tries():
            i = self._get(pk)
            if not i:
                if self._one(**self._update(pk, "-", "set lease=:l, done=:no, fails=:zero", "attribute_not_exists(pk)",
                                            l=_n(now + lease), no={"BOOL": False}, zero=_n(0))):
                    return "first", None
            elif i["done"]["BOOL"]:
                return "done", json.loads(i["result"]["S"])
            elif float(i["lease"]["N"]) > now:
                return "busy", None
            elif self._one(**self._update(pk, "-", "set lease=:l", "done=:no and lease=:old",
                                          l=_n(now + lease), no={"BOOL": False}, old=i["lease"])):
                return "again", None

    def finish(self, key, result, event):
        pk = "FX#" + key
        for _ in self._tries():
            failed = self._write({"Update": self._update(pk, "-", "set done=:yes, #r=:r", "done=:no", yes={"BOOL": True},
                                                         no={"BOOL": False}, r=_s(json.dumps(result)))
                                  | {"ExpressionAttributeNames": {"#r": "result"}}}, self._put(self._event_item(event)))
            if failed is None:
                return result
            if failed:
                return json.loads(self._get(pk)["result"]["S"])

    def fail(self, key, event):
        pk = "FX#" + key
        for _ in self._tries():
            if self._write({"Update": self._update(pk, "-", "set lease=:zero add fails :one", zero=_n(0), one=_n(1))},
                           self._put(self._event_item(event))) is None:
                return int(self._get(pk)["fails"]["N"])

    def release(self, key):
        self._one(**self._update("FX#" + key, "-", "set lease=:zero", "done=:no", zero=_n(0), no={"BOOL": False}))

    # ---------- buttons ----------

    def add_codes(self, codes):
        for _ in self._tries():
            gone = _n(int(time.time()) + KEEP_CODES)
            if self._write(*(self._put({**_key("CODE#" + c.code), "code": _s(json.dumps(astuple(c))), "used": {"BOOL": False},
                                        "gone": gone}) for c in codes)) is None:
                return

    def code(self, code):
        i = self._get("CODE#" + code)
        return Code(*json.loads(i["code"]["S"])) if i and not i["used"]["BOOL"] else None

    # ---------- budgets and the kill switch ----------

    def reserve(self, budget, amount, cap):
        if amount > cap:
            return False
        return self._one(**self._update("SPEND#" + budget, "-", "add amount :a", "attribute_not_exists(amount) or amount<=:room",
                                        a=_n(amount), room=_n(cap - amount)))

    def settle(self, budget, amount):
        self._one(**self._update("SPEND#" + budget, "-", "add amount :a", a=_n(amount)))

    def spent(self, budget):
        i = self._get("SPEND#" + budget)
        return int(i["amount"]["N"]) if i else 0

    def stopped(self):
        i = self._get("SWITCH")
        return bool(i and i["stopped"]["BOOL"])

    def set_stopped(self, value):
        self._one(**self._update("SWITCH", "-", "set stopped=:v", v={"BOOL": bool(value)}))

    # ---------- trace ----------

    def _event_item(self, e: Event):
        # Events of one moment must stay in order, and two callers must never
        # write to the same place.
        with self._lock:
            self._last = max(self._last + 1, time.time_ns())
            order = f"{self._last:020d}-{secrets.token_hex(4)}"
        return {**_key("EV#" + e.request_id, order), "event": _s(json.dumps(astuple(e)))}

    def log(self, event):
        self.db.put_item(TableName=self.table, Item=self._event_item(event))

    def trace(self, request_id):
        return [Event(*json.loads(i["event"]["S"])) for i in self._query("EV#" + request_id)]
