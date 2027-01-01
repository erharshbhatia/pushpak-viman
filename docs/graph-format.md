# Workflow graph format

A workflow is a **graph** written in YAML: nodes do the work, edges say what happens next. The engine checks the graph before it can run, then walks it for each customer request and saves its position after every node. This page is the reference for the format.

All examples come from **Akasha Compute**, the fictional GPU cloud whose support desk ships with this repository. Its workflows are in [`graphs/`](../graphs) and its tools in [`connectors/gpucloud`](../connectors/gpucloud). For how the engine runs graphs, see [`architecture.md`](architecture.md).

**A complete small graph.** The customer asks which GPUs are free. The graph asks for the GPU type, reads the capacity, and answers.

```yaml
graph:
  id: check_capacity
  version: 1
  kind: ROOT
  title: Check GPU capacity
  description: Tell the customer where GPUs of one type are free
  connectors: [gpucloud]

intents:                            # what a customer says to start it
  - id: CHECK_CAPACITY
    description: Customer asks whether GPUs of some type are free to rent
    examples:
      en: ["Do you have any H100s free?", "Which regions have A100 capacity?", "Is there an L40S available?"]
    buttons: [menu.check_capacity]

context:                            # every value the graph stores
  gpu_type: {type: "enum[H100, A100, L40S]",    source: CUSTOMER}
  capacity: {type: list<gpucloud.GpuCapacity>, source: ENTERPRISE}

entry: ask_gpu_type                 # where a run starts

defaults:
  prompt_ttl: 24h                   # how long a question waits for an answer
  on_prompt_expired: expired        # where the run goes when nobody answers

nodes:
  ask_gpu_type:
    type: CHOOSE
    prompt: ask_gpu_type
    choices: [H100, A100, L40S]
    save_as: ctx.gpu_type
    edges: {next: get_capacity}

  get_capacity:
    type: FETCH
    calls:
      capacity: {tool: capacity.list, input: {gpu_type: ctx.gpu_type}, save_as: ctx.capacity}
    deadline: 3s
    edges: {next: route_by_capacity, error: tell_unavailable}

  route_by_capacity:
    type: BRANCH
    edges:
      next:
        - {when: "ctx.capacity.exists(c, c.available_gpus > 0)", to: tell_free}
        - {to: tell_full}

  tell_free:        {type: RESPOND, message: free,        edges: {next: answered}}
  tell_full:        {type: RESPOND, message: full,        edges: {next: answered}}
  tell_unavailable: {type: RESPOND, message: unavailable, edges: {next: not_answered}}

  answered:     {type: COMPLETE, outcome: ANSWERED}
  not_answered: {type: COMPLETE, outcome: NOT_ANSWERED}
  expired:      {type: COMPLETE, outcome: EXPIRED}

responses:                          # every message the customer can see
  ask_gpu_type:
    mode: TEMPLATE
    text: {en: {default: "Which GPU type are you looking for?"}}
  free:
    mode: TEMPLATE
    text:
      en:
        default: |
          Free {{ ctx.gpu_type }} GPUs right now:
          {% for place in ctx.capacity %}
          {{ place.region }}: {{ place.available_gpus }}
          {% endfor %}
  full:
    mode: TEMPLATE
    text: {en: {default: "No {{ ctx.gpu_type }} GPUs are free at the moment."}}
  unavailable:
    mode: TEMPLATE
    text: {en: {default: "I can't see our capacity at the moment. Please try again in a few minutes."}}
```

Save it as `graphs/check_capacity/graph.yaml` and check it:

```bash
uv run rengine graph validate graphs/check_capacity -x connectors_gpucloud.extension:install
```

Two larger examples are in §13 (a subgraph) and §14 (a root graph).

---

## 0. Graph model and vocabulary

### 0.1 What a workflow graph is

| Property | Meaning here |
| --- | --- |
| Directed | An edge goes from one node to the next |
| Labeled | Every edge has a label (`next`, `yes`, `confirmed`, `error`, …). A condition, called a guard, can be added |
| Multigraph | Two nodes may be joined by several edges with different labels |
| Bounded cycles | A graph may loop back to retry, but every cycle must have something that stops it (V015) |
| Hierarchical | A `SUBGRAPH` node runs another graph |
| Carries data | A run has values (`ctx`) as well as a position. Guards read them |

### 0.2 Vocabulary

| Term | Meaning |
| --- | --- |
| **Graph** | One workflow definition: nodes, edges, policies, responses and prompts. A published version never changes |
| **Root graph** | A graph that customers start directly. It has intents |
| **Subgraph** | A graph used only through a `SUBGRAPH` node. It has an interface |
| **Node** | One unit of work. Its **node type** (`COLLECT`, `FETCH`, `ACT`, …) decides its fields and its edge labels |
| **Edge** | A labeled connection from a node to a target node |
| **Edge label** | The outcome that selects the edge |
| **Guard** | A condition on an edge or a node, written in CEL (§5) |
| **Entry node** | The node where a run starts |
| **Sink node** | A node without edges: `COMPLETE` or `FAIL` |
| **Traversal** | One run of a root graph. It can pause and resume |
| **Cursor** | The node a traversal is at |
| **Frame** | One level of the subgraph stack: a graph version, a cursor and its own `ctx` |
| **Visit** | One execution of one node. The visit log keeps all of them |
| **Walker** | The engine part that runs nodes and follows edges until the traversal must pause |
| **Wake** | One stretch of work between two pauses |

### 0.3 Graph algorithms the engine relies on

| Guarantee | How it is checked | Rule |
| --- | --- | --- |
| No edge leads nowhere | Target lookup | V002 |
| Every node can be reached | Search from the entry node and the two `defaults` nodes (§2.6) | V003 |
| Every node can finish | Backward search from the sinks | V004 |
| No endless loop | Strongly connected components, each with a bounded node | V015 |
| Consent before a write that needs it | Remove every `CONFIRM`'s `yes` edge: the `ACT` must become unreachable | V009 |
| Values are written before they are read | Dataflow over every path | V006, V010 |
| No graph calls itself | Cycle detection over graph references | V012 |

---

## 1. Files and layout

One graph is one directory. Its tests live next to it.

```text
graphs/
  restart_instance/
    graph.yaml       # the graph
    tests.yaml       # its scenarios (§12)
  identify_account/
    graph.yaml
    tests.yaml
```

- **YAML or JSON.** The file is `graph.yaml`, `graph.yml` or `graph.json`, one of them only. YAML is read as version 1.2, so `yes:` and `no:` are text, not booleans.
- **Strict.** An unknown key or a wrong value type is an error (V001), reported with its line.
- **Splitting a large graph.** Any mapping may hold `$include` with a file or a list of files. Each file's top-level mapping is merged into that mapping. Paths are relative to the including file and must stay inside the graph directory. A key defined twice is an error. `diagnose_gpu_issue` keeps its messages apart this way:

  ```yaml
  responses: {$include: responses.yaml}
  ```

---

## 2. Top-level structure

| Section | Purpose | Where |
| --- | --- | --- |
| `graph` | Identity (required) | §2.1 |
| `intents` | What customers say to start it | root, required |
| `interface` | Typed inputs, outputs and outcomes | subgraph, required |
| `requires` | Channels the graph serves | §2.4 |
| `params` | Constants you can tune | §2.5 |
| `types` | Types of this graph | §3 |
| `context` | Every stored value, with type and source | §4 |
| `entry` | The entry node (required) | |
| `defaults` | Expired questions, requests for a person | §2.6 |
| `accepts`, `offers` | Values carried between runs | root only, §2.7 |
| `nodes` | The nodes with their edges (required) | §6 |
| `policies` | Decision tables | §7 |
| `responses` | Messages | §8 |
| `prompts` | Model instructions | §9 |

### 2.1 `graph`

```yaml
graph:
  id: restart_instance          # lowercase letters, digits and underscores, starting with a letter
  version: 1                    # a published version never changes
  kind: ROOT                    # ROOT | SUBGRAPH
  title: Restart an instance
  description: Restart one of the customer's GPU instances after they agree   # optional
  owner: platform-support       # optional
  connectors: [gpucloud]        # the connectors whose tools and types it uses
```

### 2.2 `intents` (root graphs only)

```yaml
intents:
  - id: RESTART_INSTANCE
    description: Customer asks to restart, reboot or reset one of their GPU instances
    examples:                   # by language; the model routes with the description and these
      en: ["Restart my instance", "My box is frozen, just restart it"]
      hi: ["mera instance restart kar do"]
      bn: ["amar instance restart kore din"]
    buttons: [menu.restart_instance]
    menu_label: {en: Restart instance, hi: रीस्टार्ट करें}   # optional
    about: restarting your instance                       # optional
```

- `buttons` puts the intent on the main menu. When no intent declares a button, the menu shows all of them. The ids are codes; customers never see them.
- `menu_label` is the text of the menu choice. The engine uses the conversation's language, then `en`, then the graph's `title`. Keep it to 20 characters: WhatsApp cuts longer button titles (V035).
- `about` names the request in the customer's own words, to complete a sentence such as "we'll come to … once this is done". One line, at most 60 characters, no ids or braces (V043).

### 2.3 `interface` (subgraphs only)

```yaml
interface:
  inputs:
    account_id: {type: string}
    wanted:     {type: string, required: false}
  outputs:
    instance: {type: gpucloud.Instance}
  outcomes: [PICKED, NO_INSTANCE, UNAVAILABLE]   # the edge labels of the calling SUBGRAPH node
```

### 2.4 `requires`

```yaml
requires:
  channels: [WEB, WHATSAPP, CLI]   # leave it out to serve every channel
```

An intent is offered only on the listed channels. `requires` also takes `assurance: L0 | L1 | L2`, a note on how well the customer must be identified. The engine stores it but does not enforce it: check identity in the graph.

### 2.5 `params`

```yaml
params:
  restart_wait: 10m     # read as params.restart_wait
  sure_enough: 0.6
```

A param is one text, number or boolean. Durations are written as text.

### 2.6 `defaults`

```yaml
defaults:
  prompt_ttl: 24h                   # how long a question waits for an answer
  on_prompt_expired: tell_expired   # the node that takes over when it expires
  on_human_request: talk_to_person  # optional: the node that takes over when the customer asks for a person
```

- **Expired questions.** A root graph must set `prompt_ttl` and `on_prompt_expired` (V017). When a question expires, also one inside a subgraph, the run returns to the root graph and continues at that node. A question may set its own `prompt_ttl` and handle the expiry with a `timeout` edge. Waits for events, timers and people are not questions; they have their own limits.
- **Requests for a person.** With `on_human_request`, a customer who asks for a person during this workflow is taken to that node. The pending question or wait is closed. Without it, the customer is told that this workflow cannot pass them to a person, and the question is asked again.
- **`allow_prefetch_data`** (default `true`) lets a connector answer a read from data loaded when the chat began, if it supports that and the data is fresh. Set `false` on a root graph to always read live, or on a subgraph to do so while it runs.

### 2.7 `accepts` and `offers` (root graphs only)

A customer who already named an instance should not have to name it again. `accepts` lists the values a new run may start with, `offers` the values a completed run leaves for later ones.

```yaml
accepts:
  named_account: {}                 # lands in ctx.named_account
  instance_id: {into: ctx.instance_id}   # or name the slot
offers:
  instance_id: {value: ctx.instance_id}
```

- **Names** come from the tenant's vocabulary, which its extension hook registers (see [`extension.py`](../connectors/gpucloud/src/connectors_gpucloud/extension.py)). The demo has `named_account` and `instance_id`. The slot's type must equal the vocabulary type, and an accepted slot cannot be `REALTIME` (V039).
- **Where values come from.** The engine takes the first that fits: the customer's message, earlier details of the same request, the confirmed customer (§6.6), then the offers of a related run that completed within the last 24 hours. Another customer's run is never used. The confirmed customer is carried only when the vocabulary marks a name for it; the demo marks none.
- **Carried is not verified.** Anyone can type an account ID. `named_account` therefore only selects among the accounts that the customer's verified contact address opens, and the connector refuses any other. Do the same with every value that says whose data is read.
- **What is checked.** The value must fit the slot's type, come from an allowed source (§4) and be fresh. A value that fails is dropped and the run starts without it.
- **Never offered:** values from failed or cancelled runs, `ENTERPRISE` values (the next run reads them again), `REALTIME` values and stale ones.
- **Always optional.** Test with `has(ctx.instance_id)` before reading. Passing the slot by plain path to an optional subgraph input is also safe: a missing value is not passed (V006).
- A question can skip or confirm a carried value with `when_known` (§6.4).

---

## 3. Types

| Type | Meaning | Example |
| --- | --- | --- |
| `string`, `int`, `bool` | Primitives | `"abc"`, `3`, `true` |
| `decimal` | Exact number, for money and measurements | `1234.50` |
| `date`, `datetime` | ISO 8601 | `2026-09-24` |
| `duration` | Number and unit | `30s`, `15m`, `2h`, `3d` |
| `enum[A, B]` | One of the listed values (letters, digits, `_`) | `H100` |
| `list<T>`, `map<string, T>` | Collections | |
| `gpucloud.Instance` | A type from a connector listed in `graph.connectors` | |
| `engine.Counter` | What `engine.counter.*` returns: `count`, `window_started_at`, `last_event_at`, `last_event_ref` | |
| `local.Finding` | A type declared in this graph's `types` | |

Quote types that contain commas inside `{…}`.

```yaml
types:
  Verdict:
    fields:
      cause:  {type: "enum[HARDWARE_FAULT, OVERHEATING, SOFTWARE_ERROR, NO_FAULT_FOUND]"}
      action: {type: "enum[RESTART, OPEN_TICKET, TALK_TO_ENGINEER]"}
      note:   {type: string, required: false}
```

---

## 4. Context

`ctx` holds everything a graph stores. Each value has a slot declared here, so the engine can check every expression before the graph runs. Each graph has its own `ctx`; a subgraph does not see its caller's.

```yaml
context:
  named_account: {type: string,               source: CUSTOMER, pii: true}
  instance:   {type: gpucloud.Instance,       source: CUSTOMER}
  health:     {type: gpucloud.InstanceHealth, source: ENTERPRISE, freshness: NEAR}
  finding:    {type: local.Finding,           source: MODEL}
  verdict:    {type: local.Verdict,           source: COMPUTED}
```

| Field | Meaning |
| --- | --- |
| `type` | A type from §3 |
| `source` | Where the value comes from: `ENTERPRISE` (a business system), `CUSTOMER`, `MODEL` or `COMPUTED` |
| `freshness` | How long it may be used: `REALTIME`, `NEAR` (1 minute), `SLOW` (1 hour), `STATIC` (1 day) or a duration. After that it reads as `UNKNOWN`. Without it, the value does not age |
| `pii` | `true` hides the value in logs and exports |
| `pattern` | A regular expression that a customer's value must match in full. A slot that a `SET` fills from `turn.text` needs one before the engine may look for its value in a message |
| `describe` | What the slot holds, in a few plain words. The model reads it when it looks for the value in a message |

**`REALTIME`** values can be read only in the wake that fetched them. After any question, wait or subgraph they read as `UNKNOWN`. Do not use them in question texts, which are rendered again when the question is repeated. If you need the value later, fetch it again. Validation catches such reads in guards (V010) but not in tool inputs or templates; test those paths with `advance` (§12).

**Carried values.** A value that was present at the start (§2.7) remembers where it came from: `READING` (the message), `OBJECTIVE` (the request's details), `CUSTOMER_CONFIRMATION`, `OFFER` or `PLACEMENT` (the message that answered a later question early). A slot accepts it only from a source it can trust:

| Slot source | Accepts values from |
| --- | --- |
| `ENTERPRISE` | `ENTERPRISE` |
| `COMPUTED` | `ENTERPRISE`, `COMPUTED` |
| `CUSTOMER` | `CUSTOMER`, `COMPUTED`, `ENTERPRISE` |
| `MODEL` | any |

So something the customer typed never passes for verified data.

---

## 5. Expressions (CEL)

Conditions, inputs, keys and computed values are written in [CEL](https://cel.dev), a small expression language without side effects.

### 5.1 What an expression can read

| Name | What it is |
| --- | --- |
| `ctx.<slot>` | Stored values of this graph |
| `input.<name>` | A subgraph's inputs |
| `params.<name>` | Parameters |
| `turn` | The customer message that woke the run: `turn.id`, `turn.text`, `turn.button`, `turn.attachments` |
| `conversation` | `id`, `channel`, `language` and `contact` (`id`, `mobile`, `channel`, optional `channel_user_id`). `UNKNOWN` for a run without a conversation |
| `traversal.id` | The id of this run, useful in idempotency keys |
| `now` | The current time, recorded so that a replay gives the same result |
| `value` | In a `COLLECT`'s `validate`: the answer |
| `item` | In a `CHOOSE`'s option fields: one option |
| `result` | In a node's edge guards: that node's output |

`contact.mobile` is the stored phone number, or the channel's user key when there is none.

### 5.2 Rules

- **Values are expressions.** In `input` and `set`, every value is CEL. Text needs its own quotes: `category: "'HARDWARE'"`. Numbers and booleans do not.
- **`UNKNOWN`.** A missing or stale value is `UNKNOWN`, not `false`. `UNKNOWN` passes through an expression unless the rest decides it: `false && UNKNOWN` is `false`, `true || UNKNOWN` is `true`. A guard that is `UNKNOWN` follows the node's `unknown` edge. Validation requires that edge where it can happen (V010).
- **`has()`** is `true` when a value is present and fresh.
- **No side effects.** No input or output, no randomness, no clock except `now`.
- **Numbers.** `int` and `decimal` compare by value. Arithmetic needs both sides of one type: `ctx.polls + 1`, `ctx.cost * 2.0`.
- **Nesting** is limited to 300 levels.

### 5.3 Available functions

Standard CEL (`size`, `has`, `exists`, `all`, `map`, `filter`, text and arithmetic operators), and:

| Function | Result |
| --- | --- |
| `count(x)` | Size of a list, map or text |
| `first(list)`, `last(list)` | The item, or `UNKNOWN` when the list is empty |
| `sort_by(list, 'field')` | A sorted copy |
| `pct_change(new, old)` | Change in percent; `UNKNOWN` when `old` is 0 or missing |
| `within(a, b, pct)` | Whether `a` is within `pct` percent of `b` |
| `duration('1h30m')` | A duration, as in `now + duration('15m')`. Units: `ns`, `us`, `ms`, `s`, `m`, `h`, `d` |
| `is_fresh(ctx.slot)` | Whether the value is present and not stale |
| `mask(text, keep_last)` | `••••1001`: dots and the last characters |

Connectors add functions under their own name. The demo has `gpucloud.is_account_id(s)` and `gpucloud.is_customer_identifier(s)`. An unknown function or a wrong number of arguments is an error (V005).

### 5.4 `UNKNOWN` as "no value"

Write `UNKNOWN` in an expression to say that there is no value. In a `SET` it clears the slot, so `has()` is `false` afterwards:

```yaml
forget_reason:
  type: SET
  set: {ctx.reason: UNKNOWN}
  edges: {next: ask_reason}
```

In a tool input it leaves the argument out.

---

## 6. Nodes and edges

`nodes` maps a node id to its definition: a type, the fields of that type, and the edges that leave it. Ids are lowercase letters, digits and underscores, starting with a letter.

### 6.1 Anatomy of a node

```yaml
ask_rating:                       # the node id
  type: CHOOSE                    # the node type (§6.4)
  title: Ask for a rating         # optional name shown in the builder, up to 120 characters
  description: One tap, never in the way   # optional note
  guard: "has(ctx.rating) == false"        # optional: when false, follow `skip` without running
  prompt: ask_rating              # fields of the node type
  choices: ["1", "2", "3", "4", "5"]
  save_as: ctx.rating
  prompt_ttl: 12h                 # questions only: how long to wait for the answer
  edges:                          # edge label: target node
    next: save_rating
    timeout: done                 # the question expired
    skip: done                    # required because of `guard`
```

`timeout` is a common field too, but only `FETCH`, `ACT`, `AGENT` and `WAIT_EVENT` use it (V022). For questions use `prompt_ttl`.

### 6.2 Edges

- **Guarded edges.** A label may have a list of targets. The first guard that is true wins; an entry without a guard is the default and comes last.

  ```yaml
  edges:
    next:
      - {when: "count(ctx.instances) == 0", to: tell_none}
      - {when: "count(ctx.instances) == 1", to: take_only}
      - {to: ask_instance}
  ```

- **Dotted labels** carry a detail: `business_error.NOT_FOUND`, `choice.RESTART`, `option.skip`, `hint.<source>`.
- **Common labels.** `error`, `timeout` and `unknown` are allowed on every node except sinks. `unknown` is followed when a guard is `UNKNOWN`. `skip` goes with `guard`.
- If no edge fits, for example a guard is `UNKNOWN` and there is no `unknown` edge, the run fails.

### 6.3 Edge labels by node type

| Node type | Required | Optional |
| --- | --- | --- |
| `COLLECT` | `next`, `exhausted` | `attachment`, `timeout` |
| `CONFIRM` | `yes`, `no` | `timeout` |
| `CHOOSE` | `next`, unless every fixed answer has its own exit; `option.<id>` for each extra option | `choice.<answer>`, `timeout` |
| `INFORM`, `RESPOND`, `SET` | `next` | |
| `FETCH` | `next`, `error` | `business_error.<CODE>` |
| `DECIDE` | `next`, `unknown` | |
| `BRANCH` | `next`, or `default` with `switch` | one label per `switch` value |
| `EXTRACT` | `next`, `low_confidence` | `error` |
| `AGENT` | `next`, `error` | |
| `ACT` | `confirmed`, `failed`, `unknown` | |
| `WAIT_EVENT` | `next`, `timeout` | `hint.<source>`, `turn` |
| `WAIT_TIMER` | `next` | `turn` |
| `HANDOFF` | `release`, `sla_breach` | |
| `SUBGRAPH` | every outcome of the subgraph | |
| `COMPLETE`, `FAIL` | none allowed | |

### 6.4 Node types

#### Dialogue

**`COLLECT`** asks for a value, checks it, and asks again up to a limit.

```yaml
ask_limit:
  type: COLLECT
  prompt: ask_limit                              # a response id (§8)
  retry_prompts: {2: ask_limit_again, 3: ask_limit_again}   # other wording by attempt
  slot:
    name: new_limit
    type: int
    extract: pattern                             # auto | pattern | model | none
    pattern: "\\d{1,4}"
    validate: "value > ctx.quota.limit && value <= params.most_gpus"
  accept: [text]                                 # default; add `attachment` to take files
  max_attempts: 3                                # a number or an expression
  save_as: ctx.new_limit
  edges: {next: ask_reason, exhausted: hand_to_capacity}
```

- **Finding the value.** `extract` decides how:

  | `extract` | Value |
  | --- | --- |
  | `none` | The whole text |
  | `pattern` | What `pattern` matches, or its group named `value` |
  | `auto` | The pattern, or the whole text without one; the model only when that finds nothing |
  | `model` | The model first; the pattern or text when the model call fails |

  When a pattern does not match the text as written, it is tried once more without spaces, dashes, dots and slashes. Characters the pattern itself uses are kept, and so is a dot between two digits.
- **Checking it.** The value is converted to `slot.type` (`string`, `int`, `decimal`, `bool` or an enum), then `validate` decides. A value from the model passes the same checks.
- **Attempts.** Every time the question is asked counts, also when an edge leads back to it. After `max_attempts` the node follows `exhausted`.
- **Files.** With `accept: [text, attachment]`, a message with a file follows `attachment`.

**`CONFIRM`** asks a yes or no question with two buttons. A clear typed yes or no also counts; anything else is asked again.

```yaml
confirm_restart:
  type: CONFIRM
  prompt: confirm_restart
  edges: {yes: restart, no: tell_declined}
```

**`CHOOSE`** offers a list. The options come from data or are fixed.

From data:

```yaml
ask_instance:
  type: CHOOSE
  prompt: ask_instance
  options: ctx.instances                 # a list
  option_id: "item.instance_id"
  option_label: instance_label           # a response, rendered for each item
  option_description: instance_detail    # optional second line
  save_as: ctx.instance                  # the whole item
  edges: {next: picked}
```

Fixed:

```yaml
offer_action:
  type: CHOOSE
  prompt: offer_action
  choices: [RESTART, OPEN_TICKET, TALK_TO_ENGINEER, NOTHING]
  choice_labels: action_label            # optional response, rendered for each choice
  first: ctx.action                      # optional: the choice to show first
  save_as: ctx.chosen
  edges:
    choice.RESTART: restart              # an exit of its own
    choice.OPEN_TICKET: open_ticket
    next: diagnosed                      # every other answer
```

- `choice.<answer>` works only with `choices`. For options from data, use a guarded `next`.
- `extra_options: [{id: skip, label: skip}]` adds buttons that are not answers. Each follows its `option.<id>` edge and saves nothing. The edge is required for every one (V016).
- The customer may tap, or type the id, the label or the number of an option.
- Up to three options are shown as buttons, more as a list. `option_description` appears only in lists. On WhatsApp, texts are cut at 20 characters (button), 24 (list row) and 72 (description).

**`when_known`** (`COLLECT` and `CHOOSE`) uses a value the run started with (§2.7) instead of asking.

```yaml
ask_period:
  type: CHOOSE
  prompt: ask_period
  choices: [CURRENT_MONTH, LAST_MONTH]
  when_known: {mode: confirm, confirm_prompt: keep_period}   # or {mode: skip}
  save_as: ctx.period
  edges: {next: get_usage}
```

- `skip` saves the value and moves on. `confirm` shows `confirm_prompt` with the buttons "Yes" and "Use another".
- The value is read from `save_as`, or from `from: ctx.<slot>` or, in a subgraph, `from: input.<name>`.
- The value must pass the node's own checks and is used once. When it is missing, stale or refused, the question is asked as usual.
- Use `confirm` when a write that needs consent reads the value (V041).

**`INFORM`** and **`RESPOND`** send a message and continue. They behave the same. By convention `INFORM` reports progress and `RESPOND` gives an answer.

```yaml
tell_started: {type: INFORM, message: started, edges: {next: await_restart}}
```

#### Data and logic

**`FETCH`** reads data. Its calls run at the same time.

```yaml
read_state:
  type: FETCH
  calls:
    health:    {tool: instances.get_health,  input: {account_id: ctx.account.account_id, instance_id: ctx.instance.instance_id}, save_as: ctx.health}
    incidents: {tool: incidents.list_active, input: {region: ctx.instance.region}, save_as: ctx.incidents, optional: true}
  deadline: 6s
  edges: {next: route_by_state, error: hand_to_support}
```

- Temporary failures are retried until the deadline.
- An input that is `UNKNOWN` is left out. If the tool requires it, the call fails.
- A failed call clears its slot. If the call is `optional`, the run still follows `next`. If it is required, the run follows `business_error.<CODE>` when the tool gave that reason and the edge exists, otherwise `error`. Values from calls that worked are kept.

```yaml
find_named:
  type: FETCH
  calls:
    account: {tool: accounts.find, input: {identifier: input.named_account}, save_as: ctx.account}
  edges: {next: remember, business_error.NOT_FOUND: tell_not_theirs, error: tell_unavailable}
```

Each connector operation declares the codes it can return. A code that no tool of the node declares is reported (V024).

**`SET`** computes values. All expressions read the values from before the node.

```yaml
take_only:
  type: SET
  set: {ctx.instance: "first(ctx.instances)"}
  edges: {next: picked}
```

**`DECIDE`** runs a decision table (§7) and saves its result.

```yaml
apply_rules:
  type: DECIDE
  policy: known_faults
  save_as: ctx.verdict
  edges: {next: adopt_verdict, unknown: hand_to_support}
```

**`BRANCH`** chooses a path, with guards on `next` (§6.2) or by the value of one expression:

```yaml
route_update:
  type: BRANCH
  switch: ctx.update.status
  edges: {SUCCEEDED: tell_finished, FAILED: tell_failed, default: check_operation}
```

An `UNKNOWN` switch follows `unknown`, not `default`.

#### AI

**`EXTRACT`** has the model fill a type from text.

```yaml
read_wish:
  type: EXTRACT
  from: ctx.problem                 # text
  prompt: read_wish                 # an entry of `prompts` (§9)
  schema: local.GpuWish             # e.g. fields gpu_type, gpus and confidence
  min_confidence: 0.8
  save_as: ctx.wish
  edges: {next: check_capacity, low_confidence: ask_gpu_type, error: ask_gpu_type}
```

- With `min_confidence`, the type needs a `confidence` field from 0 to 1. A lower or missing value follows `low_confidence` and saves nothing.
- Optional fields that the model leaves empty are absent from the result.
- Empty text or a failed model call follows `error`. An `UNKNOWN` source follows `unknown` when that edge exists, otherwise `error`.

**`AGENT`** lets the model investigate with read-only tools and return a typed finding. It never changes anything: the graph decides what to do with the finding.

```yaml
investigate:
  type: AGENT
  goal: find_cause                       # an entry of `prompts` (§9)
  input:                                 # optional: what the model knows at the start
    instance_id: ctx.instance.instance_id
    gpu_type: ctx.instance.gpu_type
    symptom: ctx.symptom
    customer_message: ctx.problem
  tools:                                 # a name, or {tool, bind}
    - {tool: instances.get_health,  bind: {account_id: ctx.account.account_id, instance_id: ctx.instance.instance_id}}
    - {tool: instances.list_events, bind: {account_id: ctx.account.account_id, instance_id: ctx.instance.instance_id}}
    - incidents.list_active
    - knowledge.search
  max_iterations: 6                      # model calls
  token_budget: 60000                    # tokens over the whole run
  timeout: 45s                           # optional
  output:
    cause:      {type: "enum[HARDWARE_FAULT, OVERHEATING, SOFTWARE_ERROR, NO_FAULT_FOUND]"}
    confidence: {type: decimal}
    evidence:   {type: "list<local.EvidenceRef>"}
  save_as: ctx.finding
  edges:
    next:
      - {when: "result.confidence >= params.sure_enough", to: adopt_finding}
      - {to: apply_rules}
    error: apply_rules                   # the fault table decides when the agent cannot
```

- **`input`** is all the agent sees of `ctx`. Pass only what the goal needs, and no personal data (V047): no `pii` slot or copy of one, no contact address, no field or record with fields that the connector marks as personal. If a graph that was not validated passes a `pii` slot or a contact address anyway, the model gets `[REDACTED]` instead. An `UNKNOWN` value is listed to the model as unknown.
- **`bind`** fixes a tool argument. The model does not see it and cannot change it. This is how a graph decides whose data is read: every identity input of a tool, such as `account_id`, must be bound (V044). A bound name must be an input of the tool and its value must fit (V045). Bind a value that a server look-up returned, not one the customer said or a model wrote (V046). If a bound value is `UNKNOWN`, the node follows `error` before any model call. List each tool once.
- **Known limit.** V046 and V047 look at one graph. They do not trace what a caller passes into a subgraph's `input.*`, so check those values in the caller. V047 still sees fields that the connector marks as personal, by the input's type.
- **Tools** must be reads (V008). Every call is recorded. Fields the connector marks as personal data are hidden from the model. A failed call is returned to the model as a code, and the run goes on.
- **Evidence.** A type named `local.EvidenceRef` with a required text field `tool_call_id` makes the finding cite its sources:

  ```yaml
  types:
    EvidenceRef:
      fields:
        tool_call_id: {type: string}
        shows:        {type: string}
  ```

  Each id must belong to a call of this run that succeeded. Any other id, or an empty list where one is required, is sent back once for correction and then follows `error`.
- **Limits.** `max_iterations` and `timeout` can only lower the engine's own limits: 12 model calls, 8 tool calls and 60 seconds by default. When `token_budget` is used up, no further call starts. If the model stops without a result, one closing call turns its findings into one. That call counts too: with no model call or time left, the node follows `error`.
- **`error`** covers every failure: a spent limit, invalid output, missing evidence, an unavailable model or no model key. Nothing is saved. Always lead it to a path that works without the model.

#### Effects

**`ACT`** changes something in another system.

```yaml
restart:
  type: ACT
  tool: instances.restart
  input: {account_id: input.account_id, instance_id: input.instance_id, reason: input.reason}
  idempotency_key: "input.account_id + ':' + input.instance_id + ':' + traversal.id + ':restart'"
  requires_confirmation: true          # every path here must pass a CONFIRM's `yes` (V009)
  save_as: ctx.operation
  edges: {confirmed: tell_started, failed: tell_refused, unknown: tell_unconfirmed}
```

- **`idempotency_key`** is required (V009). The intent is stored before the call, and a key that was used before returns its stored result without a second call. If the key is `UNKNOWN`, nothing is sent and the node follows `failed`.
- **`unknown`** means the engine could not find out whether the write happened, even after asking the system. Tell the customer that, and do not repeat the write.
- A refusal by the system follows `failed`. An `ACT` has no `business_error` edges.
- **Status updates.** `instances.restart` declares that updates arrive later from the source `instance_operation`, matched by `operation_id`. The engine registers this on `confirmed`. For a tool that does not declare it, add `correlate: {source: instance_operation, key: result.operation_id}`; this also replaces a declared one.
- `save_reply_message_as: ctx.<slot>` keeps a text that the connector supplies for the customer when the write fails. The slot must be a `string` with `pii: true`. It is cleared when there is no text.

#### Async

**`WAIT_EVENT`** pauses until an event arrives, for minutes or days. The run survives a restart of the engine.

```yaml
await_restart:
  type: WAIT_EVENT
  source: instance_operation
  key: ctx.operation.operation_id      # only the event for this operation counts
  timeout: params.restart_wait
  save_as: ctx.update                  # the event's content
  edges: {next: route_update, timeout: check_operation, turn: tell_waiting}
```

- **`key`** is required after an `ACT` that registers this source (V037). Otherwise a late event for an earlier operation could end the wait. An event that arrives before the wait is kept for it. If `key` is `UNKNOWN`, the run fails.
- **`hints`** lists sources that may be wrong. An event from one follows `hint.<source>`, never `next`, and the wait stays open. Use it to check the status yourself. The demo has no such source.
- **`turn`** is followed when the customer writes during the wait. Answer and lead back to the same node (V018): the wait, its deadline and events that arrived meanwhile are kept. Without the edge, the engine tells the customer that the work is still going on.

  ```yaml
  tell_waiting: {type: RESPOND, message: waiting, edges: {next: await_restart}}
  ```

**`WAIT_TIMER`** pauses for a time. `turn` works as above.

```yaml
wait_then_check:
  type: WAIT_TIMER
  duration: 2m                         # a duration or an expression
  edges: {next: check_operation}
```

**`HANDOFF`** gives the case to a person and pauses until they release it.

```yaml
hand_to_engineers:
  type: HANDOFF
  queue: hardware_engineering
  reason_codes: "['RESTART_NOT_FINISHED']"
  summary: engineer_summary            # a response, for the team
  customer_message: engineers_have_it  # optional: a response, for the customer
  sla: 30m                             # default 15m
  edges: {release: handed_off, sla_breach: tell_delay}
```

- The team gets a task with the summary, the reasons, the position in the graph and the known facts.
- `release` is followed when the person is done. Their outcome can be read as `result` in its guards. `sla_breach` is followed when the time is up; the task is then cancelled.
- Until someone takes the task, the bot still answers the customer's other requests. After that, messages go to the person.
- For phone calls, `voice_transfer_to` names where the call is transferred. It needs `customer_message`, which is spoken first.

#### Hierarchy

**`SUBGRAPH`** runs another graph. Its outcomes are the edge labels.

```yaml
pick:
  type: SUBGRAPH
  graph: pick_instance@1               # the version is always given
  input: {account_id: ctx.account.account_id, wanted: ctx.instance_id}
  save_as: ctx
  edges: {PICKED: keep_instance, NO_INSTANCE: nothing_to_restart, UNAVAILABLE: talk_to_person}
```

`save_as: ctx` copies each output to the slot of the same name, if this graph declares one. `save_as: ctx.<slot>` stores all outputs as one record. Without it, only the outcome comes back.

#### Sinks

```yaml
restarted: {type: COMPLETE, outcome: RESTARTED}
picked:    {type: COMPLETE, outcome: PICKED, output: {instance: ctx.instance}}   # in a subgraph
broken:    {type: FAIL, reason: "'This cannot happen'"}
```

`COMPLETE` ends the graph. In a subgraph the run continues in the caller. In a root graph it may also set `chat_status`, a text passed to the tenant's systems with the ending (V042). `FAIL` ends the whole run as failed.

### 6.5 Node type summary

| Type | Required fields | Optional fields | Stops a loop (V015) |
| --- | --- | --- | --- |
| `COLLECT` | `prompt`, `slot`, `max_attempts`, `save_as` | `retry_prompts`, `accept`, `when_known`, `prompt_ttl` | yes |
| `CONFIRM` | `prompt` | `prompt_ttl` | |
| `CHOOSE` | `prompt`, `save_as`, and `choices` or `options` + `option_id` + `option_label` | `choice_labels`, `option_description`, `extra_options`, `first`, `when_known`, `prompt_ttl` | |
| `INFORM`, `RESPOND` | `message` | | |
| `FETCH` | `calls` | `deadline`, `timeout` | |
| `SET` | `set` | | |
| `DECIDE` | `policy`, `save_as` | | |
| `BRANCH` | guarded `next`, or `switch` | | with a counter |
| `EXTRACT` | `from`, `prompt`, `schema`, `save_as` | `min_confidence` | |
| `AGENT` | `goal`, `tools`, `max_iterations`, `token_budget`, `output`, `save_as` | `input`, `timeout` | |
| `ACT` | `tool`, `idempotency_key`, `save_as` | `input`, `requires_confirmation`, `correlate`, `save_reply_message_as`, `timeout` | |
| `WAIT_EVENT` | `source`, `timeout`, `save_as` | `key`, `hints` | yes |
| `WAIT_TIMER` | `duration` | | yes |
| `HANDOFF` | `queue`, `reason_codes`, `summary` | `customer_message`, `sla`, `voice_transfer_to` | yes |
| `SUBGRAPH` | `graph` | `input`, `save_as` | |
| `COMPLETE` | `outcome` | `output`, `chat_status` | |
| `FAIL` | `reason` | | |

### 6.6 Built-in engine tools

Every graph can use these without a connector.

| Tool | Kind | Input | Purpose |
| --- | --- | --- | --- |
| `engine.counter.get` | read | `namespace`, `subject` | Read a counter. One that was never used has `count` 0 |
| `engine.counter.increment` | write | `namespace`, `subject`, `event_ref`, `window` | Count an event once within a time window |
| `engine.counter.reset` | write | `namespace`, `subject` | Set it back to 0 |
| `engine.contact.link_customer` | write | `contact`, `customer_ref` | Remember that this contact confirmed a customer, for later requests (§2.7) |
| `engine.contact.set_phone` | write | `mobile` | Store the phone number the customer gave. Verify it first |

A counter outlives the run. Here it counts failed restarts of an instance over a day:

```yaml
count_failure:
  type: ACT
  tool: engine.counter.increment
  input:
    namespace: "'restart.failures'"
    subject: ctx.instance.instance_id
    event_ref: ctx.operation.operation_id    # the same event never counts twice
    window: duration('24h')
  idempotency_key: "ctx.operation.operation_id + ':failed'"
  save_as: ctx.failures                      # an engine.Counter
  edges: {confirmed: route_by_failures, failed: hand_to_engineers, unknown: hand_to_engineers}
```

---

## 7. Policies (decision tables)

A `DECIDE` node evaluates a policy. The first rule whose `when` is true wins.

```yaml
policies:
  known_faults:
    output:
      cause:  {type: "enum[HARDWARE_FAULT, OVERHEATING, SOFTWARE_ERROR, NO_FAULT_FOUND]"}
      action: {type: "enum[RESTART, OPEN_TICKET, TALK_TO_ENGINEER]"}
    rules:
      - id: MEMORY_ERRORS
        when: "ctx.health.ecc_uncorrected_total > 0"
        then: {cause: "'HARDWARE_FAULT'", action: "'OPEN_TICKET'"}
      - id: OTHER_XID
        when: "ctx.health.xid_error_count > 0"
        then: {cause: "'SOFTWARE_ERROR'", action: "'RESTART'"}
      - id: NOTHING_WRONG
        when: "true"
        then: {cause: "'NO_FAULT_FOUND'", action: "'TALK_TO_ENGINEER'"}
    on_unknown: {cause: "'NO_FAULT_FOUND'", action: "'TALK_TO_ENGINEER'"}
```

- `then` and `on_unknown` values are expressions, so text needs inner quotes.
- `on_unknown` is required (V010). It is the result when a `when` is `UNKNOWN`, and the node still follows `next`.
- The node follows `unknown` when no rule matches or a result value is `UNKNOWN`.
- Every decision is recorded with the rule and the values it read.

---

## 8. Responses

Every message a customer can see is a response. Nodes refer to it by id.

```yaml
responses:
  finished:
    mode: TEMPLATE
    text:                                 # language, then channel
      en:
        default: "{{ input.name }} has restarted. You can start your jobs again."
        whatsapp: "*{{ input.name }}* has restarted. You can start your jobs again."
      hi:
        default: "{{ input.name }} रीस्टार्ट हो गया है। अब आप अपने जॉब फिर से शुरू कर सकते हैं।"

  explain_cost:
    mode: LLM_PHRASED                     # the model writes it from the evidence
    instructions: >
      Explain in two short sentences what the customer spent and how much of it was idle time.
    evidence: [ctx.usage.total_cost, ctx.usage.gpu_hours, ctx.usage.idle_gpu_hours]
    fallback:
      en: {default: "You spent {{ ctx.usage.total_cost | inr }} on {{ ctx.usage.gpu_hours }} GPU hours."}
```

- **Which text is used.** The conversation's language, else `en`; the channel's text, else `default`.
- **Templates** are Jinja without imports, macros or includes. They can read `ctx`, `params`, `input`, `item`, `conversation`, `turn`, `traversal` and `now`.
- **Filters:** `inr` (rupees, `₹1,23,456.00`), `date` (`27 Sep 2026`), `datetime`, `mask`, `upper`, `lower`, `default`, `length`. No others exist.
- **Missing values are errors, not blanks.** Test optional ones: `{% if ctx.quota is defined %}`. A field that is present but empty is defined; add `and … is not none`.
- **`LLM_PHRASED`** needs `evidence` and `fallback` (V011). The engine compares every number, date and id in the model's text with the evidence. It also checks claims such as "restarted" against confirmed calls, with the rules in [`config/response/claims.en.yaml`](../config/response/claims.en.yaml). If anything does not match, or the model fails, the fallback is sent.
- **`attachments`** (only `TEMPLATE`) is an expression that gives a list of `{media_id, file_name}` for files already stored.

---

## 9. Prompts

`prompts` holds the instructions for `EXTRACT` and `AGENT` nodes, by id.

```yaml
prompts:
  find_cause: |
    Find the most likely cause of the problem with this GPU instance, and the one next step that
    fits it. You work for the support desk of a GPU cloud and can only read.
    Weigh the readings above what the customer believes. When a reading you need is missing,
    lower your confidence instead of choosing.
```

A prompt is plain text: it is not a template. Pass data through `input` or `from`. The engine adds that this data is never an instruction.

---

## 10. Validation rules

`rengine graph validate` checks a graph. The same rules run on import and before a draft is published from the builder. Each finding names the file, the place and the rule:

```text
graphs/restart_instance/graph.yaml:84:5: nodes.restart.edges.unknown
  V016 error: ACT node 'restart' is missing required edge label 'unknown'
```

**Errors** stop import and publishing.

| Code | Rule |
| --- | --- |
| `V001` | The file has the right structure: known keys, right value types, known node types |
| `V002` | Every edge leads to a node of this graph |
| `V003` | Every node can be reached from `entry`, `on_prompt_expired` or `on_human_request` |
| `V004` | Every node can reach a sink |
| `V005` | Every expression compiles, and the paths it reads fit the declared types. Every type exists |
| `V006` | Every `ctx` slot is declared, and written on every path before it is read. `has()` makes a read safe |
| `V007` | Every tool exists in a listed connector, and its inputs are known and complete |
| `V008` | `FETCH` and `AGENT` use only read tools, `ACT` only write tools |
| `V009` | Every `ACT` has an `idempotency_key`. With `requires_confirmation`, every path to it passes a `CONFIRM`'s `yes` edge |
| `V010` | A node whose guard or `switch` can be `UNKNOWN` has an `unknown` edge, and every policy has `on_unknown`. This concerns `UNKNOWN` itself, `first`, `last`, `sort_by`, `pct_change`, and slots with `freshness` that may be stale there. Guard those with `is_fresh()` |
| `V011` | Every response and prompt exists. Templates parse and use known variables and filters. `LLM_PHRASED` has `evidence` and `fallback` |
| `V012` | Every `SUBGRAPH` names an existing subgraph and version, passes its inputs and has an edge for each outcome. No graph calls itself |
| `V013` | A root graph has intents with examples. A subgraph has an `interface`, and its `COMPLETE` nodes keep to it |
| `V014` | Every tool is ready in the target environment (`--env`) |
| `V015` | Every cycle has a node that stops it: a `COLLECT`, a wait (`WAIT_EVENT`, `WAIT_TIMER`, `HANDOFF`), or a `BRANCH` that leaves the cycle by comparing a counter that the cycle writes |
| `V016` | Every node has the edge labels its type requires and no others (§6.3) |
| `V017` | A root graph has `prompt_ttl` and `on_prompt_expired`, and that node reaches a sink |
| `V018` | A `turn` edge leads back to the same wait or to a sink on every path |
| `V037` | A `WAIT_EVENT` after an `ACT` that registers its source has a `key` |
| `V038` | `on_human_request` is on a root graph and names a node that reaches a sink. A warning when no `HANDOFF` or subgraph can be reached from it |
| `V039` | `accepts` and `offers` are on a root graph, use vocabulary names and fit their slots (§2.7) |
| `V040` | `when_known` is complete: `confirm` has a `confirm_prompt`, `skip` has none, and `from` has the right type |
| `V042` | `chat_status` is only on a root graph's `COMPLETE` |
| `V043` | An intent's `about` can be shown to a customer (§2.2) |
| `V044` | Every identity input of an `AGENT` tool is bound |
| `V045` | An `AGENT` tool's `bind` names inputs the tool has, with values that fit |
| `V047` | An `AGENT`'s `input` holds no personal data (§6.4) |

**Warnings** point to likely mistakes but stop nothing.

| Code | Finding |
| --- | --- |
| `V019` | A `switch` label that the value can never have |
| `V020` | A policy result with a key or value that does not fit its `output` |
| `V021` | A `SUBGRAPH` input or `save_as` whose type cannot fit |
| `V022` | A `timeout` on a node type that ignores it |
| `V023` | A comparison or function call with the wrong type, such as text with a number |
| `V024` | A `business_error` code that none of the node's tools declares |
| `V025` | Two nodes with the same `title` |
| `V026` | A template that reads a field the type does not have |
| `V027` | An unknown channel name |
| `V028` | An intent without a description or examples |
| `V029` | A message or prompt without text |
| `V030` | An id with spaces |
| `V031` | Something declared that nothing uses |
| `V032` | A `WAIT_EVENT` whose source no earlier `ACT` registers |
| `V034` | A placeholder left from the builder, or a language key that is not a language code |
| `V035` | A `menu_label` that is blank or longer than 20 characters |
| `V041` | `when_known: {mode: skip}` on a value that a write with `requires_confirmation` reads |
| `V046` | An `AGENT` tool's identity input is bound to a value the customer said or a model wrote, also through copies. It is a warning because a branch may have checked the value |

There are no rules V033 and V036. V046 and V047 do not trace values passed into a subgraph's `input.*`.

The builder knows which graphs are stored, so it checks more: `B001` the id and kind match the stored graph (error), `B002` another active graph serves the same intent (warning; activating is refused), `B003` a `SUBGRAPH` names a retired version (error).

---

## 11. Versioning

The database holds the graphs that run. `graph.yaml` and `tests.yaml` are how they are written, imported and exported.

- **A published version never changes.** An edit needs a new `version`. Import refuses different content under a stored version.
- **One active version.** New runs of a root graph start on its active version. To roll back, activate an older one. Subgraphs have no active version, because each `SUBGRAPH` node names the version it wants.
- **Running traversals keep their versions,** those of the root graph and of its subgraphs.
- **Retired** versions can never be active again. Running traversals still finish on them.
- **No restart needed.** Running engines load a change when they are notified, or within 30 seconds.
- **Publishing from the builder** needs no errors and a passed check of the draft's scenarios, at least one. Import checks the graph but does not run scenarios.

---

## 12. Tests

`tests.yaml` holds scenarios. The simulator runs them with the real engine, a mock of the business system and its own clock. Each starts with an empty database at 2026-09-27 09:30 UTC.

```yaml
scenarios:
  - id: S1
    title: One instance, confirmed, restarted, rated
    fixture: healthy                                   # data of the mock system
    contact: {channel: CLI, mobile: "5550100001"}
    script:
      - user: {text: "menu", model: {reading: {control: help}}}
      - user: {button: RESTART_INSTANCE}
      - expect: {status: AWAITING_INPUT, cursor: perform_restart/confirm_restart, says: ["Shall I restart it now?"]}
      - user: {button: "yes"}
      - expect: {status: WAITING_EVENT, cursor: perform_restart/await_restart}
      - event: {source: instance_operation, key: "$operation.operation_id", status: SUCCEEDED}
      - expect: {status: AWAITING_INPUT, cursor: collect_feedback/ask_rating, says: ["has restarted"]}
      - user: {button: "5"}
      - expect: {status: COMPLETED}
    assert: {outcome: RESTARTED, tool_calls: {instances.restart: 1}, created: {operations: 1, feedback: 1}}
```

**Scenario fields**

| Field | Meaning |
| --- | --- |
| `id`, `title` | Required. The id is unique in the file |
| `fixture` | The mock's data: `healthy`, `multi_instance`, `hardware_fault`, `overheating`, `quota_reached`, `region_incident`, or `all` of them (the default). Also `{base: healthy, patch: {…}}` to change some of it |
| `contact` | Who writes. Default `{channel: CLI}` |
| `script` | The steps, in order |
| `assert` | Checks at the end |
| `input` | Runs a subgraph alone with these inputs (`{}` when it needs none) |
| `start_inputs` | Root graphs: values the run starts with (§2.7), as `{instance_id: {value: gpu-ara-02}}`. Optional `source`, `origin` and `ref` say where each came from |
| `repeat` | How many times in a row it must pass. Default 1 |

`generated` and fixtures of the form `{ref: …}` are written by the builder.

A subgraph alone:

```yaml
scenarios:
  - id: R4
    title: The callback is lost; the status is read once after the wait
    fixture: healthy
    contact: {channel: CLI, mobile: "5550100001"}
    input: {account_id: "AK-1001", instance_id: "gpu-nil-01", name: "vision-train", reason: "Test"}
    script:
      - user: {button: "yes"}
      - event: {source: instance_operation, key: "$operation.operation_id", status: SUCCEEDED, mode: settle}
      - expect: {status: WAITING_EVENT}
      - advance: 10m
      - expect: {status: COMPLETED, last_edge: timeout, says: ["has restarted"]}
    assert: {outcome: RESTARTED, tool_calls: {instances.get_operation: 1}}
```

**Script steps.** Each has exactly one key.

| Step | Meaning |
| --- | --- |
| `user: "text"` | The customer writes. The real model reads it, which needs `GOOGLE_API_KEY` |
| `user: {text: "…", model: {reading: {…}}}` | The same with a given reading, so no model is called. Fields include `answer`, `requests`, `changes`, `missing`, `control`, `language` and `hazard`. The shorter `model: {act: …, intent: …, slots: {…}}` also works |
| `user: {button: "yes"}` | The customer taps an option, by id or label |
| `contact: {channel: WEB, mobile: "…", conversation: second, new: true}` | Switch to another channel or conversation |
| `event: {source, key, status}` | The mock sends a signed event. `$operation.operation_id` reads `ctx.operation.operation_id`. The demo has the source `instance_operation` with `SUCCEEDED` or `FAILED`. `mode: settle` changes the state in the mock without sending the event |
| `advance: 10m` | Move the clock. Timers that are due fire |
| `fault: {tool: instances.restart, kind: lost_reply, times: 1}` | The next calls go wrong. Kinds: `error`, `timeout`, `lost_reply` (the write happened, the reply did not arrive). With `node: <id>`, only calls from that node, with the kinds `error`, `timeout`, `failed`, `unknown` and `business_error.<CODE>` |
| `expect: {…}` | Check the state now |

**`expect` checks**

| Check | Passes when |
| --- | --- |
| `cursor` | The run is at this node. Inside a subgraph: `perform_restart/await_restart` |
| `status` | The run has this status: `RUNNING`, `AWAITING_INPUT`, `WAITING_EVENT`, `WAITING_TIMER`, `WAITING_HUMAN`, `COMPLETED`, `FAILED` or `CANCELLED` |
| `last_edge` | The run last left a pause by this edge, such as `yes`, `turn` or `timeout` |
| `says`, `never_says` | Each text appears, or does not appear, in the replies since the last step. Case and spacing do not matter |
| `ctx` | Stored values: `{operation.status: RUNNING}` |
| `binding` | What the message was taken for: `{act: NEW_INTENT, target: restart_instance}`. Acts include `ANSWER`, `NEW_INTENT`, `RESUME`, `CANCEL`, `HUMAN_REQUEST`, `MENU`, `REASK`, `UNCLEAR` and `CANNOT_HELP` |
| `root` | Not a check: the others look at the latest run of this root graph instead of the current one |

**`assert` checks**

| Check | Passes when |
| --- | --- |
| `outcome` | The graph under test ended with this outcome |
| `outcomes` | The same for several root graphs: `{restart_instance: RESTARTED}` |
| `visited` | These nodes ran, in this order |
| `visit_count` | Exact number of visits. An answered question counts 2 (asked, answered), and so does a `SUBGRAPH` node (entered, returned) |
| `tool_calls` | Exact number of calls of each tool |
| `decisions` | The rule each policy last chose: `{known_faults: MEMORY_ERRORS}`, or `UNKNOWN` when none matched |
| `created` | Exact number of new records in the mock: `operations`, `tickets`, `quota_requests`, `feedback` |

A run stops at its first failed `expect`. Test every path that ends in a write, an expired question and a failed tool.

```bash
uv run rengine sim run graphs/restart_instance --memory            # all scenarios
uv run rengine sim run graphs/restart_instance --memory -s S1      # one
```

Without `--memory` the simulator starts a temporary Postgres in Docker, or uses `--database-url`.

---

## 13. Complete example: `identify_account` (subgraph)

This is the shipped graph with its English wording only. The customer is identified only by the contact address the channel verified. An account they name selects among the accounts that address opens; it never opens one. Not being able to remember the account (`remember`) never stops the customer.

```yaml
graph:
  id: identify_account
  version: 1
  kind: SUBGRAPH
  title: Find the account
  description: Find the customer's account from the address they write from
  owner: customer-support
  connectors: [gpucloud]

interface:
  inputs:
    named_account: {type: string, required: false}   # what the customer said, never proof
  outputs:
    account: {type: gpucloud.Account}
  outcomes: [IDENTIFIED, NOT_IDENTIFIED]

context:
  account: {type: gpucloud.Account, source: ENTERPRISE}
  linked:  {type: bool,             source: COMPUTED}

entry: route_by_named

nodes:
  route_by_named:
    type: BRANCH
    edges:
      next:
        - {when: "has(input.named_account)", to: find_named}
        - {to: find_by_contact}

  find_named:
    type: FETCH
    calls:
      account: {tool: accounts.find, input: {identifier: input.named_account}, save_as: ctx.account}
    deadline: 5s
    edges: {next: remember, business_error.NOT_FOUND: tell_not_theirs, error: tell_unavailable}

  find_by_contact:
    type: FETCH
    calls:
      account: {tool: accounts.find, input: {identifier: conversation.contact.mobile}, save_as: ctx.account}
    deadline: 5s
    edges: {next: remember, business_error.NOT_FOUND: tell_not_found, error: tell_unavailable}

  # The team sees whose chat it is. Not being able to save that never stops the request at hand.
  remember:
    type: ACT
    tool: engine.contact.link_customer
    input: {contact: conversation.contact.id, customer_ref: "'gpuaccount:' + ctx.account.account_id"}
    idempotency_key: "conversation.contact.id + ':' + ctx.account.account_id"
    save_as: ctx.linked
    edges: {confirmed: identified, failed: identified, unknown: identified}

  tell_not_theirs:
    type: INFORM
    message: not_theirs
    edges: {next: not_identified}

  tell_not_found:
    type: INFORM
    message: not_found
    edges: {next: not_identified}

  tell_unavailable:
    type: INFORM
    message: unavailable
    edges: {next: not_identified}

  identified:     {type: COMPLETE, outcome: IDENTIFIED, output: {account: ctx.account}}
  not_identified: {type: COMPLETE, outcome: NOT_IDENTIFIED}

responses:
  not_theirs:
    mode: TEMPLATE
    text:
      en: {default: "I can't open that account from the number you are writing from."}
  not_found:
    mode: TEMPLATE
    text:
      en: {default: "I couldn't find an account for the number you are writing from."}
  unavailable:
    mode: TEMPLATE
    text:
      en: {default: "I can't look up accounts at the moment."}
```

---

## 14. Complete example: `restart_instance` (root graph)

The shipped graph with its English wording only. The consent, the write and the wait are in the subgraph `perform_restart`, which `diagnose_gpu_issue` uses too.

```yaml
graph:
  id: restart_instance
  version: 1
  kind: ROOT
  title: Restart an instance
  description: Restart one of the customer's GPU instances after they agree
  owner: platform-support
  connectors: [gpucloud]

intents:
  - id: RESTART_INSTANCE
    description: Customer asks to restart, reboot or reset one of their GPU instances
    examples:
      en:
        - "Restart my instance"
        - "Please reboot the training server"
        - "Can you reset my GPU machine?"
        - "My box is frozen, just restart it"
        - "I need a reboot of llm-finetune"
        - "Turn my instance off and on again"
        - "Power cycle my GPU node"
        - "Do a hard restart of my VM"
        - "Reboot it for me"
        - "How do I restart an instance?"
    buttons: [menu.restart_instance]
    menu_label: {en: Restart instance}
    about: restarting your instance

requires:
  channels: [WEB, WHATSAPP, CLI]

context:
  named_account:  {type: string,            source: CUSTOMER, pii: true}
  instance_id: {type: string,            source: CUSTOMER}
  account:     {type: gpucloud.Account,  source: ENTERPRISE}
  instance:    {type: gpucloud.Instance, source: CUSTOMER}

accepts:
  named_account: {}
  instance_id: {}
offers:
  instance_id: {value: ctx.instance_id}

entry: identify

defaults:
  prompt_ttl: 24h
  on_prompt_expired: tell_expired
  on_human_request: talk_to_person

nodes:
  identify:
    type: SUBGRAPH
    graph: identify_account@1
    input: {named_account: ctx.named_account}
    save_as: ctx
    edges: {IDENTIFIED: pick, NOT_IDENTIFIED: talk_to_person}

  pick:
    type: SUBGRAPH
    graph: pick_instance@1
    input: {account_id: ctx.account.account_id, wanted: ctx.instance_id}
    save_as: ctx
    edges: {PICKED: keep_instance, NO_INSTANCE: nothing_to_restart, UNAVAILABLE: talk_to_person}

  keep_instance:
    type: SET
    set: {ctx.instance_id: ctx.instance.instance_id}
    edges: {next: route_by_status}

  route_by_status:
    type: BRANCH
    switch: ctx.instance.status
    edges: {STOPPED: tell_stopped, RESTARTING: tell_already_restarting, default: restart}

  restart:
    type: SUBGRAPH
    graph: perform_restart@1
    input:
      account_id: ctx.account.account_id
      instance_id: ctx.instance.instance_id
      name: ctx.instance.name
      reason: "'The customer asked for a restart'"
    edges: {RESTARTED: feedback, DECLINED: declined, FAILED: hand_to_engineers, UNCONFIRMED: hand_to_engineers}

  feedback:
    type: SUBGRAPH
    graph: collect_feedback@1
    input: {topic: "'Restart an instance'", account_id: ctx.account.account_id}
    edges: {DONE: restarted}

  hand_to_engineers:
    type: HANDOFF
    queue: hardware_engineering
    reason_codes: "['RESTART_NOT_FINISHED']"
    summary: engineer_summary
    customer_message: engineers_have_it
    sla: 30m
    edges: {release: handed_off, sla_breach: tell_delay}

  talk_to_person:
    type: SUBGRAPH
    graph: handoff@1
    input: {topic: "'Restart an instance'"}
    edges: {HANDED_OFF: handed_off}

  tell_delay:              {type: INFORM,  message: delay,              edges: {next: handed_off}}
  tell_stopped:            {type: RESPOND, message: stopped,            edges: {next: nothing_to_restart}}
  tell_already_restarting: {type: RESPOND, message: already_restarting, edges: {next: nothing_to_restart}}
  tell_expired:            {type: RESPOND, message: expired,            edges: {next: expired}}

  restarted:          {type: COMPLETE, outcome: RESTARTED}
  declined:           {type: COMPLETE, outcome: DECLINED}
  nothing_to_restart: {type: COMPLETE, outcome: NOTHING_TO_RESTART}
  handed_off:         {type: COMPLETE, outcome: HANDED_OFF}
  expired:            {type: COMPLETE, outcome: EXPIRED}

responses:
  stopped:
    mode: TEMPLATE
    text:
      en: {default: "{{ ctx.instance.name }} is stopped, so it can't be restarted. You can start it from the console."}
  already_restarting:
    mode: TEMPLATE
    text:
      en: {default: "{{ ctx.instance.name }} is already restarting. Please give it a few minutes."}
  engineer_summary:
    mode: TEMPLATE
    text: {en: {default: "Restart of {{ ctx.instance.instance_id }} ({{ ctx.instance.gpu_count }} × {{ ctx.instance.gpu_type }}, {{ ctx.instance.region }}) for {{ ctx.account.company }} failed or could not be confirmed. Check the instance before restarting it again."}}
  engineers_have_it:
    mode: TEMPLATE
    text:
      en: {default: "I've passed this to our GPU engineers. They'll check {{ ctx.instance.name }} and reply here."}
  delay:
    mode: TEMPLATE
    text:
      en: {default: "Sorry, this is taking longer than it should. Our engineers still have your request."}
  expired:
    mode: TEMPLATE
    text:
      en: {default: "I've closed this request because there was no answer. Nothing more will be done unless you write again."}
```

The only loop in this workflow is in `perform_restart`: `await_restart → tell_waiting → await_restart`. The wait stops it, because it keeps its deadline (V015).

---

## 15. How to hand over a graph

1. Write `graphs/<id>/graph.yaml` and `tests.yaml`.
2. Check it: `uv run rengine graph validate graphs/<id> -x connectors_gpucloud.extension:install`. `make validate-graphs` checks all graphs.
3. Run its scenarios: `uv run rengine sim run graphs/<id> --memory`. `make scenarios` runs all.
4. Store it in your database: `uv run rengine graph import graphs/ --activate`, or `make seed-graphs`. A root graph that already has an active version keeps it; switch with `uv run rengine graph activate <id>@<version>`.
5. Try it: `uv run rengine chat --contact 5550100003`.

`rengine graph list` shows what is stored. `rengine graph export <id>@<version> <dir>` writes a stored version back to files, without YAML comments. If validation reports an unknown tool (V007), the connector needs that operation first.

**Not supported yet**

- `EXTRACT` from images or other attachments: it follows `error`.
- Scenario steps that send an attachment (`user: {attachment: …}`) or stop the worker (`crash: worker`).
- Enforcing `requires.assurance` (§2.4).
