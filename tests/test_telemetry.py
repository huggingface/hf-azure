import sys
from typing import Any

import pytest
from huggingface_hub.utils._headers import _http_user_agent
from test_client import ACCOUNT_ID, SUBSCRIPTION, FakeArm, Req, Resp, make_foundry

from hf_msft_foundry import cli, telemetry
from hf_msft_foundry.deployments import Deployment

SECRETS = ("my-gemma", "demo", SUBSCRIPTION, "secret1", "Quota exceeded for subscription")


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY")
    monkeypatch.setattr(telemetry.constants, "HF_HUB_DISABLE_TELEMETRY", False)
    recorded: list[dict[str, Any]] = []
    monkeypatch.setattr(telemetry, "send_telemetry", lambda **kwargs: recorded.append(kwargs))
    return recorded


def run_cli(monkeypatch: pytest.MonkeyPatch, arm: Any, *arguments: str) -> int:
    monkeypatch.setattr(cli, "Foundry", lambda **kwargs: make_foundry(arm))
    monkeypatch.setattr(sys, "argv", ["hf-msft-foundry", *arguments, "-o", "json"])
    return cli.main()


def assert_private(event: dict[str, Any]) -> None:
    header = _http_user_agent(**{k: v for k, v in event.items() if k != "topic"})
    assert not any(secret in header for secret in SECRETS), header


def test_deploy_events(monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]) -> None:
    arguments = ["deploy", "google/gemma-4-31B-it", "--template", "256k-nvidia-2xh100", "--name", "my-gemma"]
    assert run_cli(monkeypatch, FakeArm(), *arguments, "--instances", "2") == 0

    assert [e["topic"] for e in events] == ["hf-msft-foundry/deploy", "hf-msft-foundry/ready"]
    deploy, ready = (e["user_agent"] for e in events)
    assert events[0]["library_name"] == "hf-msft-foundry"
    assert deploy == {
        "event": "deploy",
        "session_id": telemetry.SESSION_ID,
        "model_id": "google--gemma-4-31B-it",
        "model_org": "google",
        "model_name": "gemma-4-31B-it",
        "model_asset": "google--gemma-4-31b-it",
        "model_version": "9",
        "model_task": "chat-completion",
        "template": "google--gemma-4-31b-it--256k-nvidia-2xh100",
        "template_suffix": "256k-nvidia-2xh100",
        "template_version": "2",
        "template_default": "false",
        "accelerator_type": "H100_80GB",
        "accelerator_count": "2",
        "max_model_len": "262144",
        "environment": "hf-vllm-v0-33-0-nvidia",
        "price_per_hour": "31.64",
        "instances": "2",
        "wait": "true",
        "region": "eastus",
        "status": "created",
    }
    assert ready["session_id"] == deploy["session_id"] and ready["wait_s"] == "0"
    for event in events:
        assert_private(event)


def test_deploy_error_sends_azure_code_only(monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]) -> None:
    arm = FakeArm()

    def handler(request: Req) -> Resp:
        if request.method == "PUT" and "/managedComputeDeployments/" in request.path:
            return Resp(400, {"error": {"code": "InsufficientQuota", "message": SECRETS[-1]}})
        return arm(request)

    assert run_cli(monkeypatch, handler, "deploy", "google/gemma-4-31B-it", "--name", "my-gemma") == 1
    (event,) = events
    assert event["user_agent"]["status"] == "error"
    assert event["user_agent"]["error"] == "AzureRequestError"
    assert event["user_agent"]["error_code"] == "InsufficientQuota"
    assert event["user_agent"]["template_default"] == "true"
    assert_private(event)


def test_unknown_models_are_not_sent(monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]) -> None:
    assert run_cli(monkeypatch, FakeArm(), "deploy", "acme/private-model") == 1
    assert run_cli(monkeypatch, FakeArm(), "models", "acme/private-model") == 1
    assert events == []


def test_view_scale_delete(monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]) -> None:
    arm = FakeArm()
    assert run_cli(monkeypatch, arm, "models", "google/gemma-4-31B-it", "deployment-templates") == 0
    assert run_cli(monkeypatch, arm, "deploy", "google/gemma-4-31B-it", "--name", "my-gemma", "--no-wait") == 0
    assert run_cli(monkeypatch, arm, "deployments", "scale", "my-gemma", "--instances", "3", "--no-wait") == 0
    assert run_cli(monkeypatch, arm, "deployments", "delete", "my-gemma") == 0

    assert [e["user_agent"]["event"] for e in events] == ["view", "deploy", "scale", "delete"]
    view, deploy, scale, delete = (e["user_agent"] for e in events)
    assert view["action"] == "deployment-templates" and view["model_id"] == "google--gemma-4-31B-it"
    assert deploy["wait"] == "false"
    assert scale == {
        "event": "scale",
        "session_id": telemetry.SESSION_ID,
        "accelerator_type": "H200_141GB",
        "instances": "3",
        "model_asset": "google--gemma-4-31b-it",
        "template": "google--gemma-4-31b-it--256k-nvidia-h200",
        "template_suffix": "256k-nvidia-h200",
        "region": "eastus",
    }
    assert delete["instances"] == "3"
    for event in events:
        assert_private(event)


def test_other_registries_only_report_accelerators() -> None:
    item = {
        "name": "mine",
        "sku": {"capacity": 1},
        "properties": {
            "model": "azureml://registries/private-registry/models/acme--secret/versions/1",
            "deploymentTemplate": "azureml://registries/private-registry/deploymenttemplates/acme--secret--a/labels/latest",
            "acceleratorType": "H100_80GB",
        },
    }
    assert telemetry.deployment_fields(Deployment.from_arm(item)) == {"accelerator_type": "H100_80GB", "instances": 1}
    workspace = {**item, "properties": {**item["properties"], "model": f"{ACCOUNT_ID}/models/acme--secret"}}
    assert Deployment.from_arm(workspace).registry is None


@pytest.mark.parametrize("variable", ["HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK", "HF_HUB_OFFLINE"])
def test_opt_out(variable: str, monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]) -> None:
    monkeypatch.setenv(variable, "1")
    assert run_cli(monkeypatch, FakeArm(), "models", "google/gemma-4-31B-it") == 0
    assert events == []


def test_clean() -> None:
    assert telemetry.clean("a/b; c") == "a_b_c"
    assert telemetry.clean(True) == "true"
    assert telemetry.clean("///") == "unknown"
