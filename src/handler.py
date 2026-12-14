"""S3-triggered document processing workflow handlers."""
import json
import os
import urllib.parse
import uuid
from datetime import datetime, timezone

import boto3

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")
sfn = boto3.client("stepfunctions")


def _response(status, body):
    return {"statusCode": status, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


def start_workflow(event, context):
    """Start one state machine execution for each uploaded object."""
    started = []
    for record in event.get("Records", []):
        if record.get("eventSource") != "aws:s3":
            continue
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        execution = sfn.start_execution(
            stateMachineArn=os.environ["STATE_MACHINE_ARN"],
            name=uuid.uuid4().hex,
            input=json.dumps({"bucket": bucket, "key": key, "size": record["s3"]["object"].get("size", 0)}),
        )
        started.append(execution["executionArn"])
    return {"started": started}


def validate(event, context):
    """Check that the source object exists and is below the configured size limit."""
    bucket, key = event["bucket"], event["key"]
    head = s3.head_object(Bucket=bucket, Key=key)
    limit = int(os.environ.get("MAX_OBJECT_BYTES", "10485760"))
    if head["ContentLength"] > limit:
        raise ValueError(f"Object exceeds configured limit of {limit} bytes")
    event["size"] = head["ContentLength"]
    event["contentType"] = head.get("ContentType", "application/octet-stream")
    event["etag"] = head.get("ETag", "").strip('"')
    return event


def enrich(event, context):
    """Add stable metadata; this step is the extension point for application logic."""
    event["processedAt"] = datetime.now(timezone.utc).isoformat()
    event["fileName"] = event["key"].rsplit("/", 1)[-1]
    event["processingStatus"] = "SUCCEEDED"
    return event


def store(event, context):
    """Persist one item keyed by object location for efficient lookup."""
    table = dynamodb.Table(os.environ["TABLE_NAME"])
    table.put_item(Item={
        "objectId": f"{event['bucket']}#{event['key']}",
        "bucket": event["bucket"], "key": event["key"], "fileName": event["fileName"],
        "size": int(event["size"]), "contentType": event["contentType"],
        "etag": event.get("etag", ""), "processedAt": event["processedAt"],
        "processingStatus": event["processingStatus"],
    })
    return {"objectId": f"{event['bucket']}#{event['key']}", "processingStatus": "SUCCEEDED"}


def get_item(event, context):
    """GET /items?objectId=... returns one processed-object record."""
    params = event.get("queryStringParameters") or {}
    object_id = params.get("objectId")
    if not object_id:
        return _response(400, {"message": "Provide the objectId query parameter"})
    result = dynamodb.Table(os.environ["TABLE_NAME"]).get_item(Key={"objectId": object_id})
    item = result.get("Item")
    if not item:
        return _response(404, {"message": "Item not found", "objectId": object_id})
    return _response(200, item)
