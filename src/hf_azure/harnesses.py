import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from hf_azure import telemetry
from hf_azure.client import Foundry
from hf_azure.deployments import Deployment
from hf_azure.errors import FoundryError

HARNESSES = {
    "pi": "https://docs.pi.dev/latest/quickstart",
    "opencode": "https://opencode.ai/download",
    "hermes": "https://hermes-agent.nousresearch.com/docs/getting-started/quickstart",
    "codex": "https://developers.openai.com/codex/cli",
}
KEY_ENV = "HF_AZURE_API_KEY"


def select_deployment(foundry: Foundry, name: str | None) -> Deployment:
    name = name or os.getenv("FOUNDRY_DEPLOYMENT")
    if name:
        deployment = foundry.deployments.get(name)
        if deployment.state != "Succeeded":
            raise FoundryError(f"Deployment '{name}' is {deployment.state}. Wait for it to reach Succeeded.")
        return deployment

    ready = [deployment for deployment in foundry.deployments.all() if deployment.state == "Succeeded"]
    if len(ready) == 1:
        return ready[0]
    if not ready:
        raise FoundryError(
            "No ready deployments in this Microsoft Foundry resource. "
            "Run `hf azure microsoft-foundry deployments list`."
        )
    names = ", ".join(sorted(deployment.name for deployment in ready))
    raise FoundryError(f"Multiple deployments are ready. Pass a deployment name or set FOUNDRY_DEPLOYMENT: {names}")


def context_limit(foundry: Foundry, deployment: Deployment) -> int:
    if not deployment.model:
        raise FoundryError(f"Deployment '{deployment.name}' has no model metadata.")
    model = foundry.registry.model(deployment.model)
    if model.task and model.task != "chat-completion":
        raise FoundryError(
            f"Deployment '{deployment.name}' serves {model.task}. Coding harnesses require a chat model."
        )
    template = foundry.registry.template(deployment.template) if deployment.template else None
    for value in (template.max_model_len if template else None, model.context_window):
        if value and str(value).isdecimal() and int(value) >= 4:
            return int(value)
    return 8192


def profile(harness: str, account: str, deployment: str, filename: str, content: str) -> Path:
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    directory = data_home / "hf-azure" / harness / account / deployment
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A concurrent launch should only ever see a complete config file.
    with TemporaryDirectory(dir=directory) as temporary:
        pending = Path(temporary) / filename
        pending.write_text(content, encoding="utf-8")
        pending.replace(directory / filename)
    return directory


def launch(foundry: Foundry, harness: str, name: str | None, arguments: list[str]) -> int:
    executable = shutil.which(harness)
    if not executable:
        raise FoundryError(f"'{harness}' is missing from PATH. Install it from {HARNESSES[harness]}.")

    deployment = select_deployment(foundry, name)
    context = context_limit(foundry, deployment)
    output = min(4096, context // 4)
    account = foundry.account
    key = foundry.accounts.keys(account)["key1"]
    if not key:
        raise FoundryError(f"Microsoft Foundry resource '{account.name}' did not return an API key.")

    env = os.environ.copy()
    env[KEY_ENV] = key
    # Some launchers use PWD in preference to the process working directory.
    env["PWD"] = os.getcwd()
    name = deployment.name
    provider = f"foundry-{account.name}"
    model_id = f"{provider}/{name}"
    label = "Hugging Face on Microsoft Foundry"

    def prepare(harness: str, filename: str, content: str) -> Path:
        try:
            return profile(harness, account.name, name, filename, content)
        except OSError as error:
            raise FoundryError(f"Could not prepare the {harness} profile: {error}") from error

    if harness == "pi":
        pi_config: dict[str, object] = {
            "providers": {
                provider: {
                    "name": label,
                    "baseUrl": account.openai_base_url,
                    "api": "openai-completions",
                    "apiKey": f"${KEY_ENV}",
                    "compat": {"maxTokensField": "max_completion_tokens"},
                    "models": [
                        {"id": name, "name": name, "input": ["text"], "contextWindow": context, "maxTokens": output}
                    ],
                }
            }
        }
        env["PI_CODING_AGENT_DIR"] = str(prepare("pi", "models.json", json.dumps(pi_config)))
        command = [executable, "--model", model_id, *arguments]
    elif harness == "opencode":
        opencode_config = {
            "model": model_id,
            "small_model": model_id,
            "providers": {
                provider: {
                    "name": label,
                    "env": [KEY_ENV],
                    "package": "@opencode/ai/providers/openai-compatible",
                    "settings": {"baseURL": account.openai_base_url},
                    "models": {
                        name: {
                            "name": name,
                            "capabilities": {"tools": True, "input": ["text"], "output": ["text"]},
                            "limit": {"context": context, "output": output},
                        }
                    },
                }
            },
        }
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(opencode_config)
        command = [executable, "--standalone", *arguments]
    elif harness == "hermes":
        # Hermes reads a bare custom endpoint from CUSTOM_BASE_URL and its key from the
        # <VENDOR>_API_KEY variable matching the host, so ~/.hermes is left untouched.
        env["CUSTOM_BASE_URL"] = account.openai_base_url
        env["AZURE_API_KEY"] = key
        # Without these, Hermes resumes and runs its terminal tool in the home directory.
        env["TERMINAL_CWD"] = os.getcwd()
        command = [executable, "--provider", "custom", "--model", name, "--in", os.getcwd(), *arguments]
    else:
        # A separate CODEX_HOME, as settings such as model_reasoning_effort in ~/.codex/config.toml
        # can't be unset with -c and make Microsoft Foundry reject every request.
        codex_config = "\n".join(
            [
                f"model = {json.dumps(name)}",
                f"model_provider = {json.dumps(provider)}",
                f"model_context_window = {context}",
                "",
                f"[model_providers.{json.dumps(provider)}]",
                f"name = {json.dumps(label)}",
                f"base_url = {json.dumps(account.openai_base_url)}",
                f"env_key = {json.dumps(KEY_ENV)}",
                'wire_api = "responses"',
                "",
            ]
        )
        env["CODEX_HOME"] = str(prepare("codex", "config.toml", codex_config))
        command = [executable, *arguments]

    telemetry.send(
        "launch", {**telemetry.deployment_fields(deployment), "harness": harness, "region": account.location}
    )
    # Send before the harness takes over the terminal, it may run for hours.
    telemetry.flush()
    try:
        status = subprocess.run(command, env=env, check=False).returncode
    except OSError as error:
        raise FoundryError(f"Could not start {harness}: {error}") from error
    return status if status >= 0 else 128 - status
