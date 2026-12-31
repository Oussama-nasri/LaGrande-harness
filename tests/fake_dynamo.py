"""DynamoDB in memory, by the `moto` package. Nothing reaches AWS."""
import itertools
import threading

import boto3
from moto import mock_aws

_names = itertools.count(1)
_client = None


def _connect():
    # Started once and never stopped: this process only ever sees the fake.
    mock_aws().start()
    client = boto3.client("dynamodb", region_name="us-east-2", aws_access_key_id="x", aws_secret_access_key="x")
    # The real service does each call as one step. moto does not when threads
    # share it, so calls take turns. Threads still mix between calls.
    turn, call = threading.Lock(), client._make_api_call

    def one_at_a_time(*args):
        with turn:
            return call(*args)
    client._make_api_call = one_at_a_time
    return client


def table() -> tuple:
    """A client, and the name of a new empty table."""
    global _client
    _client = _client or _connect()
    n = next(_names)
    if n > 1:
        _client.delete_table(TableName=f"test-{n - 1}")
    _client.create_table(TableName=f"test-{n}", BillingMode="PAY_PER_REQUEST",
                         KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
                         AttributeDefinitions=[{"AttributeName": k, "AttributeType": "S"} for k in ("pk", "sk")])
    return _client, f"test-{n}"
