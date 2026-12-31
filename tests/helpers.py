import os
import tempfile
import unittest
from pathlib import Path

from harness.adapters.local.simulated import (ScriptedTriage, SimBuilder, SimClock, SimFlags, SimHealth, SimMessenger,
                                              SimPublisher, answer)
from harness.adapters.local.store import SqliteStore
from harness.core.models import Feedback, Press
from harness.orchestrator import DAY, GATES, Orchestrator, Settings

#: Set by tests/__main__.py to run the same tests on the DynamoDB store.
CLOUD = os.environ.get("HARNESS_STORE") == "dynamodb"

GOOD = answer("Bigger hint button", "It is hard to hit.", "Make it 44 pixels tall.", ["It is 44 pixels tall"], ["It covers a card"], ["client_ui"])
FILES = ["client/src/ui/styles.css"]
PASSED = dict.fromkeys(GATES, True)


def spec(**over) -> dict:
    return {**GOOD, "spec": {**GOOD["spec"], **over}}


class Case(unittest.TestCase):
    """One harness with simulated services and an empty database."""
    script = [("", GOOD)]

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        if CLOUD:
            from harness.adapters.aws.dynamo import DynamoStore
            from tests.fake_dynamo import table
            self.store = DynamoStore(*table())
        else:
            self.store = SqliteStore(self.folder / "t.db")
        self.clock, self.messenger, self.builder = SimClock(), SimMessenger(), SimBuilder()
        self.flags, self.health, self.publisher = SimFlags(), SimHealth(), SimPublisher()
        self.triage = ScriptedTriage(self.script)
        self.h = self.harness()

    def everything_stored(self) -> str:
        if CLOUD:
            return str(self.store.db.scan(TableName=self.store.table))
        return (self.folder / "t.db").read_bytes().decode("latin-1")

    def harness(self, **settings) -> Orchestrator:
        return Orchestrator(Settings("owner", "chat", **settings), self.store, self.triage, self.messenger, self.builder,
                            self.flags, self.health, self.publisher, self.clock)

    def answer_with(self, reply: dict) -> None:
        self.triage.script = [("", reply)]

    def send(self, text="the hint button is small", message="m1", player="p1") -> str:
        return self.h.receive(Feedback(message, player, text))[1]

    def press(self, label: str, user="owner", chat="chat") -> str:
        return self.h.press(Press(self.messenger.button(label), user, chat))

    def state(self, rid: str) -> str:
        return self.store.get(rid).state

    def reason(self, rid: str) -> str:
        return self.store.get(rid).data.get("reason", "")

    def build(self, rid: str, attempt=1, files=FILES) -> None:
        self.h.on_build(rid, attempt, True, f"sha{attempt}", files, "https://example.invalid/pull/1")

    def to_canary(self) -> str:
        rid = self.send()
        self.press("Approve")
        self.build(rid)
        self.h.on_gates(rid, 1, "sha1", PASSED)
        self.h.on_merge(rid, "sha1")
        self.assertEqual(self.state(rid), "canary")
        return rid

    def wait(self, seconds=DAY) -> None:
        self.clock.forward(seconds)
        self.h.tick()
