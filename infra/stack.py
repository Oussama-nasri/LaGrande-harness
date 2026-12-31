"""One stack: two functions, two queues, one table, one timer, and the alarms.

    game ──▶ API Gateway ──▶ door ──▶ feedback queue ──▶ worker ──▶ model
    Telegram ──┘               └────▶ owner queue ─────────┘ ├────▶ table
                                              timer ─────────┘ ────▶ Telegram
"""
import sys
from pathlib import Path

from aws_cdk import CfnOutput, Duration, IgnoreMode, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as api
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_sqs as sqs
from aws_cdk.aws_apigatewayv2_integrations import HttpLambdaIntegration
from aws_cdk.aws_lambda_event_sources import SqsEventSource

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from harness.adapters.aws.mantle import MODELS  # noqa: E402

#: Where the owner's commands put the secrets. Never in this file or the repo.
SETTINGS = "/lagrande-harness/"
WORKER_SECONDS = 300


class HarnessStack(Stack):
    def __init__(self, scope, name, *, alert_email: str | None, origins: str, model: str, ai_cap_usd: float, budget_usd: float, **kwargs):
        super().__init__(scope, name, **kwargs)

        # No backups on purpose: they would keep players' words for weeks after
        # the 90 days promised in the game.
        table = dynamodb.Table(
            self, "Table", billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST, time_to_live_attribute="gone",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            deletion_protection=True, removal_policy=RemovalPolicy.RETAIN)

        # ---------- queues ----------
        # What fails five times ends in `lost`, which raises an alarm.
        lost = sqs.Queue(self, "Lost", enforce_ssl=True, retention_period=Duration.days(14))

        def queue(name):
            return sqs.Queue(self, name, enforce_ssl=True, retention_period=Duration.days(4),
                             visibility_timeout=Duration.seconds(WORKER_SECONDS * 6),  # AWS's advice
                             dead_letter_queue=sqs.DeadLetterQueue(queue=lost, max_receive_count=5))
        # Apart, so that a flood of feedback cannot hold up "stop".
        feedback, owner = queue("Feedback"), queue("Owner")

        # ---------- functions ----------
        code = lambda_.Code.from_asset(str(ROOT), ignore_mode=IgnoreMode.DOCKER, exclude=[
            "*", "!harness", "**/__pycache__", "harness/adapters/local", "harness/demo.py", "**/__main__.py", "harness/cloud/rehearsal.py"])

        def function(name, handler, seconds, memory, **environment):
            return lambda_.Function(
                self, name, runtime=lambda_.Runtime.PYTHON_3_14, architecture=lambda_.Architecture.ARM_64, code=code,
                handler=handler, timeout=Duration.seconds(seconds), memory_size=memory,
                environment={"SETTINGS": SETTINGS, **environment},
                log_group=logs.LogGroup(self, f"{name}Logs", retention=logs.RetentionDays.TWO_WEEKS, removal_policy=RemovalPolicy.DESTROY))

        def may_read(fn, *names):
            fn.add_to_role_policy(iam.PolicyStatement(
                actions=["ssm:GetParameter"],
                resources=[self.format_arn(service="ssm", resource="parameter", resource_name=SETTINGS.strip("/") + "/" + n) for n in names]))

        door = function("Door", "harness.cloud.door.handler", 10, 256, ORIGINS=origins,
                        FEEDBACK_QUEUE=feedback.queue_url, OWNER_QUEUE=owner.queue_url)
        for q in (feedback, owner):
            door.add_to_role_policy(iam.PolicyStatement(actions=["sqs:SendMessage"], resources=[q.queue_arn]))
        may_read(door, "webhook-secret", "owner")

        worker = function("Worker", "harness.cloud.worker.handler", WORKER_SECONDS, 256, TABLE=table.table_name, MODEL=model,
                          CAP_MICRO=str(round(ai_cap_usd * 1_000_000)))
        worker.add_to_role_policy(iam.PolicyStatement(
            actions=["dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"],
            resources=[table.table_arn]))
        # This action takes no address of a model, so a condition names the one.
        worker.add_to_role_policy(iam.PolicyStatement(
            actions=["bedrock-mantle:CreateInference"], resources=["*"],
            conditions={"StringEquals": {"bedrock-mantle:Model": MODELS[model][0]}}))
        may_read(worker, "telegram-token", "owner")
        for q in (feedback, owner):
            # Two at a time: a new account may run only ten functions at once.
            worker.add_event_source(SqsEventSource(q, batch_size=1, max_concurrency=2))
        events.Rule(self, "Timer", schedule=events.Schedule.rate(Duration.minutes(15)),
                    targets=[targets.LambdaFunction(worker, retry_attempts=0)])

        # ---------- the public address ----------
        http = api.HttpApi(self, "Api", create_default_stage=False, cors_preflight=api.CorsPreflightOptions(
            allow_origins=origins.split(","), allow_methods=[api.CorsHttpMethod.POST], allow_headers=["content-type"], max_age=Duration.days(1)))
        for path in ("/feedback", "/telegram"):
            http.add_routes(path=path, methods=[api.HttpMethod.POST], integration=HttpLambdaIntegration(path[1:].capitalize(), door))
        stage = api.HttpStage(self, "Live", http_api=http, auto_deploy=True)
        # Each route has its own limit, so a flood of one leaves room for the other.
        stage.node.default_child.add_property_override("RouteSettings", {
            "POST /feedback": {"ThrottlingRateLimit": 1, "ThrottlingBurstLimit": 5},
            "POST /telegram": {"ThrottlingRateLimit": 5, "ThrottlingBurstLimit": 10}})
        for route in http.node.find_all():
            if isinstance(route, api.CfnRoute):
                stage.node.default_child.add_resource_dependency(route)

        # ---------- alarms ----------
        if not alert_email:
            raise SystemExit("Name the address for alarms: -c alertEmail=you@example.com")
        topic = sns.Topic(self, "Alerts")
        topic.add_subscription(subscriptions.EmailSubscription(alert_email))

        def alarm(name, metric, threshold, what):
            cloudwatch.Alarm(self, name, metric=metric, threshold=threshold, evaluation_periods=1, alarm_description=what,
                             comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
                             treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING).add_alarm_action(actions.SnsAction(topic))
        alarm("LostMessages", lost.metric_approximate_number_of_messages_visible(period=Duration.minutes(5)), 1,
              "A message failed five times and was set aside")
        alarm("WorkerErrors", worker.metric_errors(period=Duration.hours(1)), 3, "The worker failed three times in an hour")
        alarm("DoorTraffic", http.metric_count(period=Duration.hours(1), statistic="Sum"), 1000,
              "Over 1,000 calls in an hour: someone may be flooding the feedback box")
        budgets.CfnBudget(
            self, "Budget",
            budget=budgets.CfnBudget.BudgetDataProperty(budget_type="COST", time_unit="MONTHLY",
                                                        budget_limit=budgets.CfnBudget.SpendProperty(amount=budget_usd, unit="USD")),
            notifications_with_subscribers=[budgets.CfnBudget.NotificationWithSubscribersProperty(
                notification=budgets.CfnBudget.NotificationProperty(comparison_operator="GREATER_THAN", notification_type=kind, threshold=at),
                subscribers=[budgets.CfnBudget.SubscriberProperty(subscription_type="EMAIL", address=alert_email)])
                for kind, at in (("ACTUAL", 50), ("ACTUAL", 100), ("FORECASTED", 100))])

        CfnOutput(self, "FeedbackUrl", value=f"{http.api_endpoint}/feedback")
        CfnOutput(self, "TelegramUrl", value=f"{http.api_endpoint}/telegram")
        CfnOutput(self, "WorkerName", value=worker.function_name)
