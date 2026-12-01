from pprint import pformat

from hf_azure.azure import ARM
from hf_azure.deployments import PENDING_STATES, DeploymentPlan


def deployment_code(plan: DeploymentPlan, *, wait: bool) -> str:
    return f"""# Requires Python 3.10+, azure-identity, and requests.
# Running this script creates billable Azure resources.
import json
import time

import requests
from azure.identity import DefaultAzureCredential

URL = {plan.url!r}
PARAMS = {{"api-version": {plan.api_version!r}}}
BODY = {pformat(plan.body, sort_dicts=False)}
WAIT = {wait!r}
PENDING_STATES = {sorted(PENDING_STATES)!r}


def main() -> None:
    with (
        DefaultAzureCredential(exclude_interactive_browser_credential=True) as credential,
        requests.Session() as session,
    ):
        def request(method: str, *, payload: dict | None = None) -> requests.Response:
            token = credential.get_token({(ARM + "/.default")!r}).token
            response = session.request(
                method, URL, params=PARAMS, headers={{"Authorization": f"Bearer {{token}}"}},
                json=payload, timeout=120,
            )
            response.raise_for_status()
            return response

        request("PUT", payload=BODY)
        while True:
            deployment = request("GET").json()
            state = deployment.get("properties", {{}}).get("provisioningState")
            if not WAIT or state == "Succeeded":
                print(json.dumps(deployment, indent=2))
                return
            if state not in PENDING_STATES:
                raise RuntimeError(f"Deployment ended in state {{state!r}}")
            time.sleep(30)


if __name__ == "__main__":
    main()
"""
