# Models and effort levels

mca's built-in catalog, with the effort levels `--effort` accepts for each model. The user's mca config can add, remove or rename models; `relay.py models --ready-only` prints what this machine actually has, grouped by provider (`--full` adds ids, vision and context windows).

- Leave `--effort` out unless the user asks for one: the run uses the model's default.
- `none` turns thinking off. `auto` lets the provider decide.
- If the user asks for a level the model lacks, use the nearest lower one it has and say so.

## `openrouter` (OpenRouter)

| Model | Efforts | Default effort |
|---|---|---|
| deepseek-v4.1 | auto low high max | auto |
| ergo-1.0 | auto | auto |
| gemini-4-argon | auto low medium high | auto |
| gemini-4-hydrogen | auto low medium high xhigh | auto |
| **glm-5.3-flash** | auto low high max | auto |
| glm-5.4 | auto low high max | auto |
| gpt-5.6-sol | auto low medium high xhigh max | auto |
| gpt-6-sol | auto low medium high xhigh max | auto |
| hy4-flash | auto | auto |
| inkling-2-small | auto minimal low medium high max | auto |
| kimi-k3.1-pro | auto low high max | auto |
| mimo-v2.6-pro | auto | auto |
| minimax-m4 | auto low medium high xhigh max | auto |
| muse-ember-1.1 | auto minimal low medium high xhigh max | auto |

## `deepseek` (DeepSeek)

| Model | Efforts | Default effort |
|---|---|---|
| **deepseek-flash** | low high max | high |
| deepseek-v4-pro | low high max | high |

## `fireworks` (Fireworks)

| Model | Efforts | Default effort |
|---|---|---|
| **deepseek-v4.1-flash** | low high max | high |
| glm-5.3 | low high max | high |
| kimi-k3.1-pro | low high max | high |
| minimax-m3.1-flash | low medium high max | high |

## `sarvam` (Sarvam)

| Model | Efforts | Default effort |
|---|---|---|
| **glm-5.3** | low high max | high |
| glm-5.3-flash | low high max | high |
| deepseek-v4.1-flash | none low high max | high |
| deepseek-v4.1-flash-interactive | none low high max | high |
| sarvam-105b | none low medium high | high |

## `stepfun` (StepFun)

| Model | Efforts | Default effort |
|---|---|---|
| **step-5** | low medium high xhigh max | high |
| step-3.5-flash | low high | high |
| step-3.5-flash-2603 | low high | high |

## `minimax` (MiniMax)

| Model | Efforts | Default effort |
|---|---|---|
| **minimax-m4** | auto low medium high xhigh max | high |
| minimax-m3.1-flash | auto low medium high xhigh max | high |
| minimax-m3 | none auto | auto |

## `opencode` (OpenCode Console)

| Model | Efforts | Default effort |
|---|---|---|
| **glm-5.3-flash** | auto low high max | high |
| glm-5.3 | auto low high max | high |
| deepseek-v4.1-flash | auto low high max | high |
| kimi-k3.1-pro | auto low high max | high |
| gemini-4-neon | auto low medium high xhigh | high |
| gemini-4-carbon | auto low medium high | high |

## `opencode-go` (OpenCode Go)

| Model | Efforts | Default effort |
|---|---|---|
| **glm-5.3-flash** | auto low high max | high |
| glm-5.4 | auto low high max | high |
| deepseek-v4.1-flash | auto low high max | high |
| kimi-k3.1-pro | auto low high max | high |
| minimax-m4 | auto low medium high xhigh max | high |
| step-5 | auto low medium high xhigh max | high |
| mimo-v2.6-flash | none auto | auto |
| mimo-v2.6-pro | none auto | auto |
| hy4-flash | none auto high | high |
| beam-contributor | auto low medium high xhigh max | high |
