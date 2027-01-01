# Pushpak Viman

**An agentic chat orchestrator for real business work, built on Google ADK and Gemini.**

Pushpak Viman lets a business describe its customer workflows as graphs, then lets customers complete them by chatting in English, Hindi or Bengali. Gemini understands the conversation and investigates. The workflow decides what may happen. Postgres makes sure it survives a crash.

The name comes from the *Pushpaka Vimana*, the flying chariot of the Ramayana that goes where its rider asks.

## Why it exists

A chatbot that only talks cannot restart a server. An agent that can do anything should not be trusted to. Pushpak Viman splits the job:

| Who | Does what |
| --- | --- |
| **Gemini, through Google ADK** | Reads each message, finds what the customer wants, fills in answers they already gave, and investigates with read-only tools |
| **Plain, testable code** | Decides what happens next from the model's reading |
| **The workflow graph** | Owns business rules, consent, writes, waits and wording |
| **The durable runtime** | Saves every step, so work resumes after a crash |

The model proposes. The workflow decides. The customer consents.

## What it can do

- **Agents inside workflows.** An `AGENT` node gives a Gemini agent a goal and a list of read-only tools. It has limits on tokens, steps and time. A workflow can require the agent to cite the tool calls behind its answer, and invented citations are rejected.
- **Safe actions.** Every write has an idempotency key, and the validator enforces customer confirmation wherever a workflow asks for it. If the result is unclear, the engine checks what happened instead of trying again.
- **Several requests in one chat.** Customers can switch topic, queue a second request and come back.
- **Multilingual.** Workflow text is written per language, and customers can mix languages or type Hindi and Bengali in Latin letters.
- **Long waits.** A workflow can pause for a signed webhook, a timer or a person, for minutes or days.
- **Safety first.** The model looks for danger in every typed message. If no model answers, word lists in each language take over.
- **Visual builder.** Edit, validate, test, compare and publish workflow versions in the browser.
- **Tenant-free engine.** Business code lives in connectors, and architecture tests stop the engine from importing it.

## The demo: a GPU data centre support desk

*Akasha Compute* is a fictional GPU cloud. Its API is a local mock, and all its customers are made up.

| Workflow | Shows |
| --- | --- |
| `diagnose_gpu_issue` | An ADK agent reads health, events, incidents and the knowledge base, then proposes a cause and a next step |
| `restart_instance` | Consent, a safe write, then waiting for a signed callback |
| `usage_and_cost` | Fetching and explaining account data |
| `request_quota_increase` | Collecting details and submitting a request |
| `emergency` | Fire, smoke and electric shock, handled ahead of everything else |

See [the demo script](docs/demo-script.md) for a guided tour.

## Quick start

You need Docker and a [Gemini API key](https://aistudio.google.com/apikey).

```bash
make setup                # creates .env
# add GOOGLE_API_KEY=... to .env
make stack                # builds and starts everything
```

Open <http://127.0.0.1:8088>.

To work on the code you also need Python 3.12, [uv](https://docs.astral.sh/uv/) and Node.js:

```bash
make sync                 # Python workspace
make up migrate           # Postgres and its schema
make seed-graphs          # import and activate the demo workflows
uvx honcho start          # mock API, engine and worker; keep this running

# in a second terminal
uv run rengine mock customers              # demo customers and their numbers
uv run rengine chat --contact 5550100003   # chat as one of them
```

> **There is no sign-in.** The builder, the chat API and the mock API are for local use. Do not expose them to a network without your own authenticating proxy.

## Checks

```bash
make check                # lint, types, architecture rules and tests; no model calls
make scenarios            # every demo workflow's scripted conversations
make test-model           # tests against the real Gemini API; costs money
make ui-check             # builder UI
```

## Repository

| Path | Contents |
| --- | --- |
| `engine/` | The generic engine: conversation, graphs, runtime, models, tools |
| `connectors/builtin/` | Generic tools every workflow can use |
| `connectors/gpucloud/`, `mocks/gpucloud_api/` | The demo business and its mock API |
| `graphs/`, `config/` | Demo workflows, wording, safety and guardrails |
| `builder-ui/` | The visual builder, live web chat and conversation history (React) |
| `simulator/` | Runs scripted conversations against real workflows |

## Learn more

- [Architecture](docs/architecture.md)
- [Graph format](docs/graph-format.md)
- [Demo script](docs/demo-script.md)

## Licence

[Apache 2.0](LICENSE)
