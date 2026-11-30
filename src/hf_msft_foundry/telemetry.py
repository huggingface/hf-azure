"""Anonymous usage telemetry sent to the Hugging Face Hub.

Only public catalog metadata is sent: models and deployment templates from the public `azure-huggingface` registry,
their accelerators and instance counts, the Azure region, and coarse outcomes such as an Azure error code. Deployment
names, Azure subscription, resource group and account names, endpoints, keys, error messages and prompts are never
sent. Set `HF_HUB_DISABLE_TELEMETRY=1` or `DO_NOT_TRACK=1` to opt out (offline mode via `HF_HUB_OFFLINE=1` also
disables it).
"""

import importlib.metadata
import os
import re
import uuid
from threading import Thread

from huggingface_hub import constants
from huggingface_hub.utils import _telemetry, send_telemetry

from hf_msft_foundry.deployments import Deployment
from hf_msft_foundry.registry import REGISTRY, Model, Template

LIBRARY = "hf-msft-foundry"
TRUTHY = frozenset({"1", "true", "yes", "on"})
UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
# A random ID per CLI invocation to correlate e.g. `deploy` with its `ready` event, never persisted.
SESSION_ID = uuid.uuid4().hex

Fields = dict[str, object]


def disabled() -> bool:
    variables = ("HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK", "HF_HUB_OFFLINE")
    if any(os.environ.get(v, "").strip().lower() in TRUTHY for v in variables):
        return True
    # `send_telemetry` also skips offline mode, whichever way `huggingface_hub` detects it.
    return bool(constants.HF_HUB_DISABLE_TELEMETRY)


def clean(value: object) -> str:
    # The user agent is a `key/value; ...` string, so values can't carry `/` or `;`.
    text = str(value).lower() if isinstance(value, bool) else str(value)
    return UNSAFE.sub("_", text.strip()).strip("_")[:120] or "unknown"


def version() -> str:
    try:
        return importlib.metadata.version(LIBRARY)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def send(event: str, fields: Fields | None = None) -> None:
    if disabled():
        return
    user_agent = {"event": event, "session_id": SESSION_ID}
    user_agent.update({k: clean(v) for k, v in (fields or {}).items() if v is not None and v != ""})
    try:
        send_telemetry(
            topic=f"{LIBRARY}/{event}", library_name=LIBRARY, library_version=version(), user_agent=user_agent
        )
    except Exception:
        pass


def flush(timeout: float = 2.0) -> None:
    # Events are sent by a daemon thread, so give it a moment before a short-lived CLI process exits.
    queue = getattr(_telemetry, "_TELEMETRY_QUEUE", None)
    if queue is None or queue.unfinished_tasks == 0:
        return
    waiter = Thread(target=queue.join, daemon=True)
    waiter.start()
    waiter.join(timeout)


def model_fields(model: Model) -> Fields:
    org, _, name = (model.hub_id or "").partition("/")
    return {
        "model_id": f"{org}--{name}" if name else model.name,
        "model_org": org if name else None,
        "model_name": name or None,
        "model_asset": model.name,
        "model_version": model.version,
        "model_task": model.task,
    }


def template_fields(model: Model, template: Template) -> Fields:
    prefix = f"{model.name.replace('.', '-')}--"
    return {
        "template": template.name,
        "template_suffix": template.name.removeprefix(prefix),
        "template_version": template.version,
        "template_default": template.name == model.default_template,
        "accelerator_type": template.accelerator_type,
        "accelerator_count": template.accelerator_count,
        "max_model_len": template.max_model_len,
        "environment": template.environment,
        "price_per_hour": template.price_per_hour,
    }


def deployment_fields(deployment: Deployment) -> Fields:
    fields: Fields = {"accelerator_type": deployment.accelerator_type, "instances": deployment.instances}
    # Deployments of models from other (possibly private) registries only report their accelerators.
    if deployment.registry == REGISTRY and deployment.model:
        prefix = f"{deployment.model.replace('.', '-')}--"
        fields.update(model_asset=deployment.model, template=deployment.template)
        if deployment.template:
            fields["template_suffix"] = deployment.template.removeprefix(prefix)
    return fields
