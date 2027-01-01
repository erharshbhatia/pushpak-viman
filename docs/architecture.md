# Architecture

## The big picture

```mermaid
flowchart LR
    C[Customer<br/>web, WhatsApp via Kafka, terminal] --> G[Turn gateway<br/>dedupe, one writer per chat]
    G --> R[Reading<br/>ADK + Gemini]
    R --> D[Rules<br/>plain code]
    G -. no model answered .-> S[Danger word lists] -.-> D
    D --> W[Graph runtime<br/>durable walker]
    W --> A[AGENT node<br/>ADK + Gemini + tools]
    A --> T[Tool gateway]
    W --> T
    T --> K[Connector] --> B[Business API]
    B -- signed webhook --> E[Event intake] --> W
    W --> P[Composer and claim check] --> C
    W <--> DB[(Postgres)]
    U[Builder UI] --> V[Builder API<br/>validate, test, publish] --> DB
```

## One customer message

1. **Accept.** The turn gateway stores the message once, even if the channel sends it twice, and takes a lease so one worker handles the chat.
2. **Match form.** A button tap, an option number or an exact option label needs no model.
3. **Read.** Anything typed goes to Gemini in one ADK run that must answer through a typed schema. It names requests, answers, language and any danger, and quotes the words it relied on. A made-up id is sent back once for correction. If the first model fails, the next in the chain is tried within the same time budget.
4. **Fall back.** If no model answers, word lists in every loaded language still look for danger, so an emergency is handled when Gemini is down.
5. **Decide.** A pure function turns the reading into a plan. It calls no model and no database, so every rule can be tested.
6. **Act.** The plan starts, resumes, answers or cancels workflow runs.
7. **Reply.** The outbound message is checked and stored in the same transaction as the step that produced it.

## Where Google ADK is used

All ADK code is in `engine/src/engine/models/adk_agent_runner.py`, behind a port named `AgentRunner`. An architecture test fails if anything else imports `google.adk`.

| Use | Tools | Purpose |
| --- | --- | --- |
| Reading a message, checking consent, filling in answers | None; must submit a typed result | Understanding |
| `AGENT` node | The node's declared read-only tools | Investigation |

Each run is an `LlmAgent` in an in-memory runner. ADK keeps no state between runs: the engine's database is the only memory, so a crash cannot leave the two disagreeing.

### Inside an `AGENT` node

```mermaid
sequenceDiagram
    participant W as Workflow
    participant A as ADK agent (Gemini)
    participant T as Tool gateway
    participant DB as Postgres
    W->>A: goal, inputs, allowed tools
    loop until it answers or a limit is reached
        A->>T: tool call
        T->>DB: record call and evidence
        T-->>A: result, evidence id
    end
    A->>W: typed answer citing evidence ids
    W->>W: check every id is a real call from this run
    W->>DB: save answer with the step
```

The controls around the agent:

- **Read-only.** Only declared read tools are offered. Writes are separate workflow nodes.
- **Bound identity.** The workflow fixes arguments such as the account id. The model cannot choose them, whatever a message or a tool result tells it. The validator refuses an unbound account, and warns when a bound one comes from something the customer typed.
- **Limits.** Tokens, model rounds, tool calls and time are all capped.
- **Evidence.** When the workflow declares an evidence field, the answer must cite real, successful calls. Invented ids get one correction, then the workflow takes its error path. The engine checks that a cited call happened, not that it proves the answer.
- **Private data.** Fields marked as personal are redacted from the agent's inputs and tool results. A customer's own message text is sent to the model.
- **A way out.** Every `AGENT` node has an `error` edge. The demo falls back to a rule table and still helps the customer.

## Durable workflows

Each visited node is saved in its own transaction, together with the messages it produced. After a crash another worker continues from the last saved step. A completed agent run is not repeated.

Writes follow a stricter protocol: record the intent, call, then record the outcome. An unclear outcome is reconciled by asking the business system what happened. It is never blindly retried.

## Whose data is it?

A chat acts only on the account of the person chatting. The channel says who that is. The demo connector passes that contact to the business API, which checks ownership again. If a customer types someone else's account id, the chat goes to a person and nothing is read or changed.

## Reading chats back

Every message is stored as it is sent or received, so the console's **Conversations** page reads the engine's own tables: who wrote what, which workflows ran, and how each reply was decided.

Saving a chat stores a name, a random link and the last message the link shows. It copies no messages. Saving again moves the link on to the latest message; deleting it ends the link and keeps the chat.

A shared link shows only the words. Phone numbers, email addresses and long numbers are hidden by pattern, so names and other details that a customer typed still show.

## Trust boundaries

| Input | Treated as |
| --- | --- |
| Customer text | Untrusted; the model may read it, the rules decide |
| Tool results | Data, never instructions |
| Model output | A proposal, checked against a schema and evidence |
| Webhooks | Rejected unless the signature is valid |
| Replies | Workflow wording is written by its author. Wording from a model is checked against a list of English success phrases, which catches many false claims but not all |

The builder API, the chat API and the mock API have no authentication. They are meant for one machine or for use behind your own proxy. They refuse requests from other sites, but anyone on the machine can open a chat as any demo customer and read every stored chat. A shared link opens on that machine only. Real customers need a channel that verifies who they are.

## Adding another business

1. Write a connector: typed operations marked read or write.
2. Describe the workflows as graphs.
3. Add wording, safety words and guardrails under `config/`.

The engine does not change. Architecture tests fail if it imports a connector, and `make domain-words` looks for a short list of demo words in it.
