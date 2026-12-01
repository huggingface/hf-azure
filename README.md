# `hf-azure`

`hf-azure` is an extension for the [`hf` CLI](https://huggingface.co/docs/huggingface_hub/guides/cli) to deploy open models from the Hugging Face Hub on [Microsoft Foundry](https://ai.azure.com/nextgen), with optimized recipes for NVIDIA A100, H100, H200, and AMD MI300X.

## Installation

```bash
hf extensions install huggingface/hf-azure
```

Or install the standalone `hf-azure` command from [PyPI](https://pypi.org/project/hf-azure/) with `uv tool install hf-azure`.

## Authentication

Authenticate with `az login`, a service principal, or a managed identity. Set `AZURE_SUBSCRIPTION_ID` and `FOUNDRY_ACCOUNT_NAME` (or pass `--subscription-id` and `--account`) to pick the subscription and Microsoft Foundry resource, or create a resource with:

```bash
hf azure microsoft-foundry accounts create my-foundry --resource-group my-foundry-rg --location eastus
```

## Deploy a model

| Model | Size | Default deployment template |
|---|---|---|
| [`zai-org/GLM-5.3-Flash`](https://huggingface.co/zai-org/GLM-5.3-Flash) | 321B | 4 x AMD Instinct MI300X at 512K context |
| [`nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8`](https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8) | 120B (12B active) | 2 x NVIDIA H100 at 256K context |
| [`google/gemma-4-26B-A4B-it`](https://huggingface.co/google/gemma-4-26B-A4B-it) | 26B (4B active) | 1 x NVIDIA A100 at 256K context |

Browse the catalog for each model's GPUs, context lengths, and hourly prices, and check GPU availability with `quota` and `capacity`.

```bash
hf azure microsoft-foundry models list
hf azure microsoft-foundry models list --search "gemma 4"
hf azure microsoft-foundry models google/gemma-4-26B-A4B-it deployment-templates
hf azure microsoft-foundry deploy google/gemma-4-26B-A4B-it --name my-gemma-4
```

Deploying uses the default recipe and waits until it's ready, usually around 20 minutes. Pass `--deployment-template 256k-nvidia-h100` for another recipe or `--no-wait` to return immediately, and delete the deployment with `hf azure microsoft-foundry deployments delete my-gemma-4 --wait` to stop billing.

### Preview a deployment

Use `--dry-run` to print the Azure deployment request as JSON, or
`--print-code` to export a standalone Python script. Both commands resolve the
model, template, and account without creating Azure resources.

```bash
hf azure microsoft-foundry deploy google/gemma-4-26B-A4B-it --name my-gemma-4 --dry-run
hf azure microsoft-foundry deploy google/gemma-4-26B-A4B-it --name my-gemma-4 --print-code > deploy.py
```

The generated script uses `azure-identity` and `requests`. It waits for the
deployment to succeed unless you pass `--no-wait` when exporting it.

## Use the endpoint

Export the key and base URL, then use the deployment name as the model in `/chat/completions` (or `/responses`, where supported).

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

Send images as base64 data URIs, as deployments can't fetch remote URLs.

## Coding agents

Launch [Pi](https://docs.pi.dev/latest/quickstart) 1.x or [OpenCode](https://opencode.ai/download) 2.x against a ready deployment of a model with tool calling. The launchers configure the endpoint and key, and the deployment name can be omitted when `FOUNDRY_DEPLOYMENT` is set or only one deployment is ready.

```bash
hf azure microsoft-foundry pi my-gemma-4
hf azure microsoft-foundry opencode my-gemma-4
```

Pass harness arguments after `--`, e.g. `--continue` to resume the latest session.

```bash
hf azure microsoft-foundry pi my-gemma-4 -- -p "Remember the codename Cedar."
hf azure microsoft-foundry pi my-gemma-4 -- --continue -p "What was the codename?"
hf azure microsoft-foundry opencode my-gemma-4 -- run "Remember the codename Cedar."
hf azure microsoft-foundry opencode my-gemma-4 -- run --continue "What was the codename?"
```

<details>
<summary>Manual provider setup</summary>

The examples use the [endpoint and key](#use-the-endpoint) with the 256K Gemma 4 template and a 4,096 token output limit, so adjust the context limit to match your deployment template.

For OpenCode, merge this provider into your project's `opencode.json` and select `foundry/my-gemma-4`.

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

For Pi, merge this provider into `~/.pi/agent/models.json`, set `baseUrl` to the value of `OPENAI_BASE_URL`, and select `foundry/my-gemma-4`.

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

## Agent skill

Give your agent the [`hf-azure` skill](https://github.com/huggingface/hf-azure/blob/main/skills/hf-azure/SKILL.md) to find models, choose recipes, and manage deployments.

```bash
npx skills add huggingface/hf-azure --skill hf-azure
```

## Commands

| `hf azure microsoft-foundry ...` | Description |
|---|---|
| `models [list\|<model> [info\|deployment-templates]]` | Browse models and their deployment templates |
| `deploy <model> [--dry-run\|--print-code]` | Deploy or preview a model |
| `deployments {list,status,wait,scale,delete}` | Manage deployments |
| `accounts {list,info,keys,create}` | Manage Microsoft Foundry resources |
| `capacity` / `quota` | Show GPU availability and quota |
| `pi` / `opencode` | Launch a coding agent on a deployment |

Pass `-o json` for machine-readable output. The `microsoft-foundry` prefix is optional for now, e.g. `hf azure deploy`.

## Telemetry

The CLI sends anonymous usage events to the Hugging Face Hub with public catalog metadata only (models, deployment templates, accelerators, instances, region, and outcomes), never names, keys, or prompts. Disable it with `HF_HUB_DISABLE_TELEMETRY=1` or `DO_NOT_TRACK=1`.
