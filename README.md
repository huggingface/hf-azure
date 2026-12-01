![Deploy open models from the Hugging Face Hub on Microsoft Foundry with hf-azure](https://huggingface.co/datasets/huggingface/documentation-images/resolve/main/hf-azure/thumbnail.png)

`hf-azure` is an extension for the [`hf` CLI](https://huggingface.co/docs/huggingface_hub/guides/cli) to deploy open models from the Hugging Face Hub on [Microsoft Foundry](https://ai.azure.com/nextgen), using optimized recipes for managed compute on NVIDIA A100, NVIDIA H100, NVIDIA H200, or AMD MI300X, and to use those deployments from your own code or coding agents.

## Installation

```bash
hf extensions install huggingface/hf-azure
```

Alternatively, install the standalone `hf-azure` command from [PyPI](https://pypi.org/project/hf-azure/) with `uv tool install hf-azure` or `pip install hf-azure`, and then run `hf-azure` wherever the examples below use `hf azure`.

```console
$ hf azure --help
usage: hf azure microsoft-foundry [-h]
                                  {models,deploy,deployments,accounts,capacity,quota,pi,opencode,hermes,codex}
                                  ...

Deploy open models from the Hugging Face collection on Microsoft Foundry

positional arguments:
  {models,deploy,deployments,accounts,capacity,quota,pi,opencode,hermes,codex}
    models              Browse the Hugging Face collection on Microsoft
                        Foundry
    deploy              Deploy a model
    deployments         Manage the deployments
    accounts            Manage the Microsoft Foundry resources
    capacity            Show the available accelerators
    quota               Show the managed compute quota
    pi                  Launch pi with a Microsoft Foundry deployment
    opencode            Launch opencode with a Microsoft Foundry deployment
    hermes              Launch hermes with a Microsoft Foundry deployment
    codex               Launch codex with a Microsoft Foundry deployment

options:
  -h, --help            show this help message and exit

The microsoft-foundry prefix is optional for now, e.g. `hf azure deploy` is
`hf azure microsoft-foundry deploy`.
```

## Authentication

Authenticate with `az login`, a service principal, or a managed identity, and then either set `AZURE_SUBSCRIPTION_ID` and `FOUNDRY_ACCOUNT_NAME` or pass `--subscription-id` and `--account` to select the Azure subscription and the Microsoft Foundry resource to use, or create a new Microsoft Foundry resource with the following command if you don't have one yet.

```bash
hf azure microsoft-foundry accounts create my-foundry --resource-group my-foundry-rg --location eastus
```

## Deploy a model

Find a model in the [Hugging Face collection on Microsoft Foundry](https://ai.azure.com/catalog/publishers/hugging%20face,huggingface) or search it with the CLI, list its deployment templates to compare the GPUs, context lengths, and hourly prices of each recipe, check the GPU availability with `quota` and `capacity`, and then deploy it.

```bash
hf azure microsoft-foundry models list --search "gemma 4"
hf azure microsoft-foundry models google/gemma-4-26B-A4B-it deployment-templates
hf azure microsoft-foundry deploy google/gemma-4-26B-A4B-it --name my-gemma-4
```

The CLI deploys the default recipe and waits until the deployment is ready, which usually takes around 20 minutes, so pass `--deployment-template 256k-nvidia-h100` to choose another recipe or `--no-wait` to return immediately, and remember to run `hf azure microsoft-foundry deployments delete my-gemma-4 --wait` once you're done to stop billing.

## Use the endpoint

Export the key and the base URL of the Microsoft Foundry resource, and then use the deployment name as the model when calling `/chat/completions`, or `/responses` for the models and templates that support it, sending images as base64 data URIs as deployments can't fetch remote URLs.

```bash
export OPENAI_BASE_URL=$(hf azure microsoft-foundry accounts info -o json | jq -r .openai_base_url)
export OPENAI_API_KEY=$(hf azure microsoft-foundry accounts keys -o json | jq -r .key1)
```

```python
from openai import OpenAI

client = OpenAI()
completion = client.chat.completions.create(
    model="my-gemma-4",
    messages=[{"role": "user", "content": "What's the capital of France?"}],
    max_completion_tokens=1024,
)
print(completion.choices[0].message.content)
```

## Coding agents

Launch [Pi](https://docs.pi.dev/latest/quickstart) 1.x, [OpenCode](https://opencode.ai/download) 2.x, [Hermes Agent](https://hermes-agent.nousresearch.com/docs/getting-started/quickstart), or [Codex](https://developers.openai.com/codex/cli) from your project directory against a ready deployment of a model with tool calling, as the CLI configures the endpoint and the key for you, and you can omit the deployment name when `FOUNDRY_DEPLOYMENT` is set or when there's only one ready deployment.

```bash
hf azure microsoft-foundry pi my-gemma-4
hf azure microsoft-foundry opencode my-gemma-4
hf azure microsoft-foundry hermes my-gemma-4
hf azure microsoft-foundry codex my-gemma-4
```

Any argument after `--` is passed to the coding agent as is, so you can for example use `--continue` to resume the latest session.

```bash
hf azure microsoft-foundry pi my-gemma-4 -- -p "Remember the codename Cedar."
hf azure microsoft-foundry pi my-gemma-4 -- --continue -p "What was the codename?"
hf azure microsoft-foundry opencode my-gemma-4 -- run "Remember the codename Cedar."
hf azure microsoft-foundry opencode my-gemma-4 -- run --continue "What was the codename?"
hf azure microsoft-foundry hermes my-gemma-4 -- -z "Remember the codename Cedar."
hf azure microsoft-foundry hermes my-gemma-4 -- --continue -z "What was the codename?"
hf azure microsoft-foundry codex my-gemma-4 -- exec "Remember the codename Cedar."
hf azure microsoft-foundry codex my-gemma-4 -- exec resume --last "What was the codename?"
```

Pi and Codex run with their own settings and sessions for each deployment, kept under `~/.local/share/hf-azure`, while OpenCode and Hermes Agent keep using your own settings, memories, and sessions, with the deployment added on top for that run only.

If you'd rather configure the coding agent yourself, the manual setups below use the [endpoint and key](#use-the-endpoint) with the 256K Gemma 4 template and a 4,096 token output limit, so adjust the context limit to match the deployment template you chose.

<details>
<summary>Pi manual setup</summary>

Merge this provider into `~/.pi/agent/models.json`, set `baseUrl` to the value of `OPENAI_BASE_URL`, and select `foundry/my-gemma-4`.

```json
{
  "providers": {
    "foundry": {
      "baseUrl": "https://my-foundry.services.ai.azure.com/openai/v1",
      "api": "openai-completions",
      "apiKey": "$OPENAI_API_KEY",
      "compat": {"maxTokensField": "max_completion_tokens"},
      "models": [
        {"id": "my-gemma-4", "name": "Gemma 4 26B A4B", "input": ["text"], "contextWindow": 262144, "maxTokens": 4096}
      ]
    }
  }
}
```

</details>

<details>
<summary>OpenCode manual setup</summary>

Merge this provider into your project's `opencode.json` and select `foundry/my-gemma-4`.

```json
{
  "providers": {
    "foundry": {
      "package": "@opencode/ai/providers/openai-compatible",
      "env": ["OPENAI_API_KEY"],
      "settings": {"baseURL": "{env:OPENAI_BASE_URL}"},
      "models": {
        "my-gemma-4": {
          "name": "Gemma 4 26B A4B",
          "capabilities": {"tools": true, "input": ["text"], "output": ["text"]},
          "limit": {"context": 262144, "output": 4096}
        }
      }
    }
  }
}
```

</details>

<details>
<summary>Hermes Agent manual setup</summary>

Merge this provider into `~/.hermes/config.yaml`, set `base_url` to the value of `OPENAI_BASE_URL`, and run `hermes --provider foundry --model my-gemma-4`.

```yaml
providers:
  foundry:
    name: Microsoft Foundry
    base_url: https://my-foundry.services.ai.azure.com/openai/v1
    key_env: OPENAI_API_KEY
    models:
      my-gemma-4:
        context_length: 262144
```

</details>

<details>
<summary>Codex manual setup</summary>

Save this profile as `~/.codex/foundry.config.toml`, set `base_url` to the value of `OPENAI_BASE_URL`, and run `codex --profile foundry`, making sure `model_reasoning_effort` isn't set in `~/.codex/config.toml`, since the profile inherits it and Microsoft Foundry rejects it for open models.

```toml
model = "my-gemma-4"
model_provider = "foundry"
model_context_window = 262144

[model_providers.foundry]
name = "Microsoft Foundry"
base_url = "https://my-foundry.services.ai.azure.com/openai/v1"
env_key = "OPENAI_API_KEY"
wire_api = "responses"
```

</details>

## Agent skill

Install the [`hf-azure` skill](https://github.com/huggingface/hf-azure/blob/main/skills/hf-azure/SKILL.md) from your project directory to give your agent the steps to find models, choose a recipe, and manage the deployments.

```bash
npx skills add huggingface/hf-azure --skill hf-azure
```

## Telemetry

The CLI sends anonymous usage events to the Hugging Face Hub with public catalog metadata only, such as the models, deployment templates, accelerators, number of instances, region, and outcome of each deployment, and never collects deployment or resource names, keys, error messages, or prompts, so you can disable it at any time by setting `HF_HUB_DISABLE_TELEMETRY=1` or `DO_NOT_TRACK=1`.
