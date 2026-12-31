"""Reads the AWS stack the way AWS would, without an account: who may do what,
and that the limits are there. Needs the "dev" extra."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import aws_cdk as cdk

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "infra"))
from stack import HarnessStack  # noqa: E402


class Stack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        app = cdk.App(outdir=cls.temp.name)
        HarnessStack(app, "T", alert_email="you@example.com", origins="https://game.example", model="gpt-oss-120b", ai_cap_usd=3,
                     budget_usd=5, env=cdk.Environment(account="111111111111", region="us-east-2"))
        cls.all = app.synth().get_stack_by_name("T").template["Resources"]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def of(self, kind):
        return {name: r["Properties"] for name, r in self.all.items() if r["Type"] == kind}

    def rights(self, function):
        """{action: resources} of one function's role."""
        out = {}
        for policy in self.of("AWS::IAM::Policy").values():
            if policy["Roles"][0]["Ref"].startswith(function):
                for s in policy["PolicyDocument"]["Statement"]:
                    for action in [s["Action"]] if isinstance(s["Action"], str) else s["Action"]:
                        out.setdefault(action, []).append(json.dumps(s["Resource"]) + json.dumps(s.get("Condition", "")))
        return out

    def test_the_door_can_only_queue_and_read_two_settings(self):
        rights = self.rights("Door")
        self.assertEqual(set(rights), {"sqs:SendMessage", "ssm:GetParameter"})
        self.assertNotIn("telegram-token", "".join(rights["ssm:GetParameter"]))
        self.assertNotIn('"*"', json.dumps(rights))

    def test_the_worker_can_call_one_model_and_nothing_wide(self):
        rights = self.rights("Worker")
        self.assertEqual({a.split(":")[0] for a in rights}, {"dynamodb", "bedrock-mantle", "ssm", "sqs"})
        self.assertFalse([a for a in rights if "*" in a])
        self.assertEqual([a for a, where in rights.items() if any(w.startswith('"*"') for w in where)], ["bedrock-mantle:CreateInference"])
        self.assertIn("openai.gpt-oss-120b", rights["bedrock-mantle:CreateInference"][0])
        self.assertNotIn("dynamodb:Scan", rights)

    def test_nothing_else_is_attached_to_the_roles(self):
        for role in self.of("AWS::IAM::Role").values():
            self.assertEqual(re.findall(r"service-role/\w+", json.dumps(role["ManagedPolicyArns"])), ["service-role/AWSLambdaBasicExecutionRole"])

    def test_every_route_has_a_limit(self):
        stage, = self.of("AWS::ApiGatewayV2::Stage").values()
        routes = {r["RouteKey"] for r in self.of("AWS::ApiGatewayV2::Route").values()}
        self.assertEqual(set(stage["RouteSettings"]), routes)
        self.assertEqual(routes, {"POST /feedback", "POST /telegram"})

    def test_only_the_game_may_call_from_a_browser(self):
        http, = self.of("AWS::ApiGatewayV2::Api").values()
        self.assertEqual(http["CorsConfiguration"]["AllowOrigins"], ["https://game.example"])

    def test_the_budget_alarm(self):
        budget, = self.of("AWS::Budgets::Budget").values()
        self.assertEqual(budget["Budget"]["BudgetLimit"], {"Amount": 5, "Unit": "USD"})
        self.assertEqual(len(budget["NotificationsWithSubscribers"]), 3)

    def test_queues_wait_longer_than_the_worker_runs(self):
        worker = next(p for p in self.of("AWS::Lambda::Function").values() if "worker" in p["Handler"])
        waits = [q["VisibilityTimeout"] for q in self.of("AWS::SQS::Queue").values() if "RedrivePolicy" in q]
        self.assertEqual(waits, [worker["Timeout"] * 6] * 2)

    def test_the_package_holds_the_code_and_nothing_else(self):
        files = {p.relative_to(a).as_posix() for a in Path(self.temp.name).glob("asset.*") for p in a.rglob("*") if p.is_file()}
        self.assertIn("harness/cloud/door.py", files)
        self.assertFalse([f for f in files if not re.fullmatch(r"harness/[\w/]+\.py", f) or "local" in f or "__main__" in f or "rehearsal" in f])

    def test_no_secret_is_in_the_stack(self):
        self.assertNotRegex(json.dumps(self.all), r"SecretString|\d{8,}:[\w-]{30,}")


if __name__ == "__main__":
    unittest.main()
