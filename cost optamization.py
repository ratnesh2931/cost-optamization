"""AWS Lambda: clean up unused EBS snapshots to reduce storage cost."""
import os
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

# Safe by default: nothing is deleted unless DRY_RUN is set to "false".
DRY_RUN = os.environ.get("DRY_RUN", "true").lower() != "false"
MIN_AGE_DAYS = int(os.environ.get("MIN_AGE_DAYS", "30"))


def lambda_handler(event, context):
    ec2 = boto3.client("ec2")
    cutoff = datetime.now(timezone.utc) - timedelta(days=MIN_AGE_DAYS)

    snapshots = []
    for page in ec2.get_paginator("describe_snapshots").paginate(OwnerIds=["self"]):
        snapshots.extend(page["Snapshots"])

    # Volume ID -> True if the volume is attached to an instance
    volumes = {}
    for page in ec2.get_paginator("describe_volumes").paginate():
        for volume in page["Volumes"]:
            volumes[volume["VolumeId"]] = bool(volume["Attachments"])

    matched, deleted, failed = [], [], []

    for snapshot in snapshots:
        snapshot_id = snapshot["SnapshotId"]
        tag_keys = {tag["Key"].lower() for tag in snapshot.get("Tags", [])}

        if "keep" in tag_keys or snapshot["StartTime"] > cutoff:
            continue
        if volumes.get(snapshot.get("VolumeId"), False):
            continue  # source volume is still in use

        matched.append(snapshot_id)
        if DRY_RUN:
            print(f"[DRY RUN] Would delete {snapshot_id}")
            continue

        try:
            ec2.delete_snapshot(SnapshotId=snapshot_id)
            deleted.append(snapshot_id)
            print(f"Deleted {snapshot_id}")
        except ClientError as error:
            # For example, a snapshot that is used by an AMI
            failed.append(snapshot_id)
            print(f"Could not delete {snapshot_id}: {error.response['Error']['Code']}")

    return {"dry_run": DRY_RUN, "matched": matched, "deleted": deleted, "failed": failed}
