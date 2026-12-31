"""Everything the harness has on AWS. From this folder:

    npx aws-cdk@2 synth                  shows what would be created. Creates nothing.
    npx aws-cdk@2 deploy -c alertEmail=  creates it

The account comes from the profile you name, and must not be the game's.
"""
import os

import aws_cdk as cdk
from stack import HarnessStack

app = cdk.App()
HarnessStack(app, "LaGrande-harness", alert_email=app.node.try_get_context("alertEmail"),
             origins=app.node.get_context("gameOrigins"), model=app.node.get_context("model"),
             ai_cap_usd=float(app.node.get_context("aiCapUsd")), budget_usd=float(app.node.get_context("budgetUsd")),
             env=cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region="us-east-2"))
cdk.Tags.of(app).add("project", "lagrande-harness")
app.synth()
