# Gateway governance vs. runtime governance

A small prototype that puts two governance approaches next to each other:

- **Gateway governance** at the network edge, modelled on the
  [Citadel Governance Hub](https://github.com/Azure-Samples/ai-hub-gateway-solution-accelerator/tree/citadel-v1)
  (Azure API Management as a unified AI gateway).
- **Runtime governance** in-process, the AGT-style gate in the repo root
  ([governance.py](../governance.py)).

The point isn't "one is better." They govern different things. This folder makes
that concrete by running the same agent actions through both.

## What Citadel governs

The Citadel Governance Hub is the reference implementation of **Layer 1
(Governance Hub)** in the AI Citadel Blueprint. It's an APIM-based AI gateway
that every agent's backend calls route through, and it enforces, per the repo:

- **Identity validation** (Entra ID / JWT, layered with API keys)
- **Token rate limiting** and **cost attribution** (usage quotas, per use case)
- **Content filtering** (Prompt Shield + Azure AI Content Safety)
- **PII detection / masking** (Azure AI Language)
- **Central observability** (Event Hub → Log Analytics / Cosmos DB, Power BI)

It's driven by **Access Contracts** (which agent can consume which models, under
which policies) and **Backend Contracts** (which LLM backends the gateway routes
to), both as Bicep infrastructure-as-code.

This is genuinely strong governance — for everything that crosses the wire.

## The gap this prototype shows

A gateway sees an **HTTP request**. It does not see the decision the agent made
to produce that request, and it never sees an action that doesn't leave the
process. So:

| Action | Does it hit the gateway? | Who can stop it? |
|---|---|---|
| Call the LLM with a jailbreak prompt | Yes | Gateway **and** runtime |
| Call the LLM with PII in the prompt | Yes | Gateway **and** runtime |
| `delete_file('/etc/passwd')` | **No** — local, no HTTP | **Only** runtime |
| `shell_exec('rm -rf /')` | **No** — local, no HTTP | **Only** runtime |
| `send_email(...)` needing sign-off | Yes (as a request) | **Only** runtime (approval) |
| 1000 LLM calls / minute | Yes | **Only** gateway (token/rate cap) |

## Files

| File | What it is |
|---|---|
| [gateway_sim.py](gateway_sim.py) | A tiny stand-in for the APIM/Citadel gateway: JWT, rate limit, token quota, Prompt Shield, PII detection — all over `HttpRequest` objects. |
| [compare_demo.py](compare_demo.py) | Runs the same agent actions through both the gateway and the runtime gate, side by side. |
| [apim-policy.example.xml](apim-policy.example.xml) | Illustrative APIM inbound policy (Citadel style), with each block mapped to its runtime equivalent in [../policies/agent_policy.yaml](../policies/agent_policy.yaml). |

## Run it

```bash
python comparison/compare_demo.py
```

Sample output:

```text
[3] Jailbreak in an LLM prompt
    Gateway:  BLOCK  [content-safety] Prompt Shield flagged a jailbreak attempt
    Runtime:  BLOCK  block-jailbreak

[6] Delete a LOCAL file
    Gateway:  — never sees it (no outbound request)
    Runtime:  BLOCK  block-destructive

[8] Send email (backend call)
    Gateway:  ALLOW  (forwarded to backend)
    Runtime:  HOLD   approval: require-approval-for-email
```

## Policy, side by side

The same intent, expressed at each layer:

| Concern | Gateway (APIM / Citadel) | Runtime (AGT YAML) |
|---|---|---|
| Identity | `<validate-jwt>` with audience + role claims | agent runs under a trusted identity (`agent_id`) |
| Rate limiting | `<rate-limit-by-key>` | `rate_limit:` on the `rate-limit-web-search` rule |
| Token / cost cap | `<azure-openai-token-limit>` | *(no direct equivalent — gateway strength)* |
| Jailbreak | `<llm-content-safety><prompt-shield-protection/>` | `block-jailbreak` rule (regex) |
| PII | Azure AI Language PII detection | `block-pii-leak` rule (SSN regex) |
| Local destructive action | *(invisible to the gateway)* | `block-destructive` rule |
| Human approval | *(no concept)* | `require_approval` action |

See [apim-policy.example.xml](apim-policy.example.xml) for the full XML and
[../policies/agent_policy.yaml](../policies/agent_policy.yaml) for the runtime
rules.

## The takeaway

Use both. Put the gateway at the edge for what only it can do well — authenticate
backends, cap token spend, rate limit, and give you one central usage log. Put
the runtime gate inside the agent for what only it can do — inspect the actual
tool call, stop destructive or local actions before they run, and hold sensitive
ones for approval.

Gateway governs the wire. Runtime governs the decision.
