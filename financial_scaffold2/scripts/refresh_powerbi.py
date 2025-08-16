#!/usr/bin/env python3
"""
refresh_powerbi.py

This script authenticates against Azure Active Directory using the
Microsoft Authentication Library (MSAL) and calls the Power BI REST
API to trigger a dataset refresh.  It optionally polls the refresh
history until the refresh completes or fails.

You must register an Azure AD App (service principal) and assign it
permission to refresh datasets (Dataset.ReadWrite.All).  Record the
Client ID, Client Secret, Tenant ID, Workspace ID and Dataset ID –
these correspond to the parameters described in the Power BI API
documentation【102187761717978†L116-L132】.

Usage:

    python refresh_powerbi.py \
      --tenant-id <GUID> \
      --client-id <GUID> \
      --client-secret <SECRET> \
      --workspace-id <GUID> \
      --dataset-id <GUID> \
      [--wait] [--interval 60]

The `--wait` flag instructs the script to poll the refresh history
endpoint until the latest refresh is completed or fails.  The
`--interval` option controls how many seconds to wait between polls.

If you omit any required parameter, the script will attempt to read it
from environment variables: `PBI_TENANT_ID`, `PBI_CLIENT_ID`,
`PBI_CLIENT_SECRET`, `PBI_WORKSPACE_ID`, `PBI_DATASET_ID`.
"""

import argparse
import os
import sys
import time
from typing import Optional

import msal  # type: ignore
import requests


AUTHORITY_TEMPLATE = "https://login.microsoftonline.com/{tenant_id}"
SCOPE = ["https://analysis.windows.net/powerbi/api/.default"]


def get_access_token(tenant_id: str, client_id: str, client_secret: str) -> str:
    authority = AUTHORITY_TEMPLATE.format(tenant_id=tenant_id)
    app = msal.ConfidentialClientApplication(
        client_id,
        authority=authority,
        client_credential=client_secret,
    )
    result = app.acquire_token_silent(SCOPE, account=None)
    if not result:
        result = app.acquire_token_for_client(scopes=SCOPE)
    if "access_token" not in result:
        raise RuntimeError(f"Failed to obtain access token: {result}")
    return result["access_token"]


def trigger_refresh(access_token: str, workspace_id: str, dataset_id: str) -> None:
    url = f"https://api.powerbi.com/v1.0/myorg/groups/{workspace_id}/datasets/{dataset_id}/refreshes"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    response = requests.post(url, headers=headers)
    if response.status_code not in (200, 202):
        raise RuntimeError(f"Refresh request failed: {response.status_code} {response.text}")
    print("Refresh initiated successfully")


def get_latest_refresh_status(access_token: str, workspace_id: str, dataset_id: str) -> str:
    url = f"https://api.powerbi.com/v1.0/myorg/groups/{workspace_id}/datasets/{dataset_id}/refreshes?$top=1"
    headers = {
        "Authorization": f"Bearer {access_token}",
    }
    response = requests.get(url, headers=headers)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to query refresh history: {response.status_code} {response.text}")
    data = response.json()
    if not data.get("value"):
        return "Unknown"
    return data["value"][0].get("status", "Unknown")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Trigger a Power BI dataset refresh via REST API")
    parser.add_argument("--tenant-id", default=os.environ.get("PBI_TENANT_ID"), help="Azure AD tenant ID (GUID)")
    parser.add_argument("--client-id", default=os.environ.get("PBI_CLIENT_ID"), help="Azure AD application (client) ID")
    parser.add_argument("--client-secret", default=os.environ.get("PBI_CLIENT_SECRET"), help="Client secret for the Azure AD application")
    parser.add_argument("--workspace-id", default=os.environ.get("PBI_WORKSPACE_ID"), help="Power BI workspace ID (GUID)")
    parser.add_argument("--dataset-id", default=os.environ.get("PBI_DATASET_ID"), help="Power BI dataset ID (GUID)")
    parser.add_argument("--wait", action="store_true", help="Wait for the refresh to complete")
    parser.add_argument("--interval", type=int, default=60, help="Polling interval in seconds when waiting for completion (default 60)")

    args = parser.parse_args(argv)

    required = ["tenant_id", "client_id", "client_secret", "workspace_id", "dataset_id"]
    for param in required:
        if getattr(args, param) is None:
            print(f"Error: --{param.replace('_', '-')} must be provided or set as an environment variable", file=sys.stderr)
            return 1

    try:
        token = get_access_token(args.tenant_id, args.client_id, args.client_secret)
        trigger_refresh(token, args.workspace_id, args.dataset_id)
        if args.wait:
            status = get_latest_refresh_status(token, args.workspace_id, args.dataset_id)
            print(f"Initial refresh status: {status}")
            while status.lower() in ("unknown", "pending", "inprogress", "running"):
                time.sleep(args.interval)
                status = get_latest_refresh_status(token, args.workspace_id, args.dataset_id)
                print(f"Refresh status: {status}")
            if status.lower() != "completed":
                print(f"Refresh finished with status: {status}")
                return 1
            print("Refresh completed successfully")
    except Exception as exc:
        print(f"Error triggering refresh: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())