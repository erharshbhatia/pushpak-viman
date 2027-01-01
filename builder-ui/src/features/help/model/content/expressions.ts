/**
 * Edges and conditions (graph-format §6.2-§6.3), CEL expressions (§5) and Jinja templates
 * (§8). The function and filter lists render live from the catalog (`GET /catalog/functions`,
 * `GET /catalog/filters`); the text here explains the ones the engine ships with, and a unit
 * test checks that every catalog function and filter without a connector namespace has one.
 */
import {
  code,
  entry,
  field,
  list,
  mistakes,
  note,
  ordered,
  p,
  table,
  type HelpTopic,
} from "../types"

/** The "Edges and conditions" topic. */
export const EDGES_TOPIC: HelpTopic = {
  id: "edges",
  group: "For developers",
  title: "Edges and conditions",
  summary:
    "Labelled edges, guarded branch lists with an else, BRANCH switch cases, and the node guard with its skip edge.",
  entries: [
    entry({
      anchor: "labels",
      title: "Labelled edges",
      blocks: [
        p(
          "An edge goes from a node to a target node and has a **label**: the outcome that selects it (`next`, `yes`, `confirmed`, `exhausted`, an outcome code, …). The label is the key and the target the value: `edges: {yes: pay, no: stop}`. Each node type has required and optional labels (V016); its topic lists them with when each fires.",
        ),
        p(
          "In the node editor, the Edges section lists the node's labels: required ones are marked `*`; \"Add edge\" offers the labels the type allows. On the canvas, drag from a node's handle to another node to connect them.",
        ),
        list(
          "Dotted labels carry a qualifier: `business_error.NOT_FOUND`, `hint.<source>`, `option.<id>`.",
          "Sinks (`COMPLETE`, `FAIL`) have no edges; every other node must be able to reach a sink (V004).",
          "Every edge target must be a node of this graph (V002).",
        ),
      ],
    }),
    entry({
      anchor: "common",
      title: "Common labels",
      blocks: [p("Labels any non-sink node may declare, in addition to its own:")],
    }),
    field({
      anchor: "label.error",
      title: "error",
      blocks: [
        p(
          "A technical failure after the connector's retries (or a model failure). Without it, such a failure fails the traversal.",
        ),
      ],
    }),
    field({
      anchor: "label.timeout",
      title: "timeout",
      blocks: [
        p(
          "The visit deadline (`timeout`) passed, or for a dialogue node the question expired (`prompt_ttl`). Required on `WAIT_EVENT`.",
        ),
      ],
    }),
    field({
      anchor: "label.unknown",
      title: "unknown",
      blocks: [
        p(
          "A guard, a `switch` or a policy input was `UNKNOWN`. Required when a condition of the node can be `UNKNOWN` (V010); required on `ACT` and `DECIDE` with their own meaning.",
        ),
      ],
    }),
    field({
      anchor: "label.skip",
      title: "skip",
      blocks: [
        p(
          "The node's guard was false, so the node did not run. Required exactly when the node has a guard.",
        ),
      ],
    }),
    field({
      anchor: "label.turn",
      title: "turn",
      blocks: [
        p(
          "`WAIT_EVENT` and `WAIT_TIMER` only: the customer wrote while the traversal waited. The detour must lead back to the same wait node or to a sink (V018); the wait keeps its deadline and buffered events. Without a `turn` edge the engine answers with a generic truthful status.",
        ),
      ],
    }),
    entry({
      anchor: "guarded",
      title: "Guarded branches",
      blocks: [
        p(
          "A label may hold a list of guarded targets instead of one target. The guards are tried in order; the first true one wins; the last entry has no guard and is the **else**. Guards may read `result` (the node's own output) besides ctx.",
        ),
        code(`edges:
  next:
    - {when: "ctx.count == 0", to: offer_more}
    - {when: "ctx.count == 1", to: use_single}
    - {to: pick_one}             # else`),
        ordered(
          'In the Edges section, press "+ condition" on a label: it becomes a list with your target as the else. (A `BRANCH` lists its conditions as "If … go to …" rows instead: see [BRANCH routing](edges#switch).)',
          'Build each `when` in the [condition builder](edges#conditions) (or "Edit as expression" to write CEL, checked as you type), pick its target, and reorder with the arrows.',
          "Keep the else last. Removing all conditions turns the list back into a single target.",
        ),
        mistakes(
          {
            code: "V001",
            text: "An entry other than the last without `when`, or a last entry with one.",
          },
          { code: "V010", text: "A guard can be `UNKNOWN` and the node has no `unknown` edge." },
        ),
      ],
      extra: { keywords: ["when", "else", "condition", "branch"] },
    }),
    entry({
      anchor: "conditions",
      title: "The condition builder",
      blocks: [
        p(
          'Conditions (a `BRANCH` route, a guarded branch, "Run this node only if…") are built as rows of **[field] [operator] [value]**. The field list is the graph\'s data (context slots and their fields, parameters, inputs, built-ins) with each type; the operators follow the type, and so does the value: a dropdown for a field with a set of values, yes/no, a number, or text (quoted for you). A value can also be another field or a parameter.',
        ),
        list(
          "Operators: is, is not, is more than / at least / less than / at most, is one of, is in the list, exists, is yes / is no, is empty / is not empty, has N items, has an item where / has no item where / has only items where, matches the pattern, is within …% of, is less than … ago / from now. See [More conditions](edges#conditions-more).",
          '"+ and" and "+ or" add rows; the and/or between rows can be switched. The line under the rows reads the condition in plain words.',
          "A row is saved once it is complete; the live check runs on what is saved.",
          '"Edit as expression" switches to the CEL text. A condition the builder can\'t show (other arithmetic, other functions, …) appears read-only as a **custom expression**, kept exactly as written; open it with "Edit as expression".',
        ),
        code(`ctx.request.status == 'OPEN' && ctx.tries > 2
# the request status is OPEN and tries is more than 2`),
      ],
      extra: {
        keywords: ["condition", "builder", "operator", "custom expression", "when", "and", "or"],
      },
    }),
    entry({
      anchor: "conditions-more",
      title: "More conditions: items, patterns, time and percent",
      blocks: [
        p(
          "The operator list follows the field: a list offers the item rows, text offers patterns, a number offers percent, a date or time offers time offsets. Every one is read back from a stored graph, so these conditions open as rows rather than as custom expressions.",
        ),
        table(
          ["Row", "What it means", "What is stored"],
          [
            [
              "[list] has an item where …",
              'At least one item matches the rows under it. The rows read the item\'s fields ("its status"); "another field of the item…" names one the type does not list.',
              "`ctx.orders.exists(item, item.status == 'OPEN')`",
            ],
            [
              "[list] has no item where …",
              "No item matches.",
              "`!ctx.orders.exists(item, item.status == 'OPEN')`",
            ],
            [
              "[list] has only items where …",
              "Every item matches (true for an empty list).",
              "`ctx.orders.all(item, item.paid)`",
            ],
            [
              "[text] matches the pattern",
              'Pick a pattern: 10-digit mobile number, email address, digits only, PIN / postcode, letters and digits only, year and month, date; or "custom pattern…" for your own regular expression.',
              "`ctx.mobile.matches('^[0-9]{10}$')`",
            ],
            [
              "[number] is within …% of [number]",
              "The engine's `within(a, b, pct)`: the difference is at most `pct` percent of the second number (inclusive). The percent can be a parameter.",
              "`within(ctx.units, ctx.usual_units, params.band_pct)`",
            ],
            [
              "[time] is less than / at least … ago",
              "Measured back from now. The duration is a fixed time (number and unit) or a parameter (in minutes, hours, … or written like `15m`).",
              "`now < ctx.last_try_at + duration('15m')`",
            ],
            [
              "[time] is less than / at least … from now",
              "Measured forward from now, e.g. a due date within the next 2 days.",
              "`ctx.due_at < now + duration('2d')`",
            ],
            [
              "[value] is in the list [list field]",
              "The value is one of the items of a list field.",
              "`ctx.code in ctx.allowed_codes`",
            ],
          ],
        ),
        note(
          "`matches()` finds the pattern anywhere in the text; the patterns offered start with `^` and end with `$` so the whole value must match. A custom pattern without them matches any text that contains it.",
        ),
      ],
      extra: {
        keywords: [
          "exists",
          "all",
          "any item",
          "no item",
          "matches",
          "regex",
          "pattern",
          "within",
          "percent",
          "duration",
          "ago",
          "from now",
          "in list",
        ],
      },
    }),
    entry({
      anchor: "switch",
      title: "BRANCH routing",
      blocks: [
        p(
          'A `BRANCH` routes in one of two ways, chosen under "Route by". **Conditions**: "If … go to …" rows tried in order, then "Otherwise go to …" (stored as a guarded `next` list). **The value of a field** (`switch`): each value names an edge, and `default` ("Anything else") catches every other value.',
        ),
        p(
          'For a field with a set of values (an `enum[...]` type) or yes/no, every value is listed with a target; a value left on "anything else" follows `default`, and "+ all remaining values" routes the rest at once. A text or whole-number field takes typed cases. A case that can never match the field\'s values is shown in red. Switching between the two ways removes the other\'s routes, after asking. `skip`, `error`, `timeout` and `unknown` are listed apart as other exits.',
        ),
        code(`route_by_kind:
  type: BRANCH
  switch: ctx.kind
  edges: {A: handle_a, B: handle_b, default: handle_other}`),
        mistakes(
          { code: "V016", text: "No `default` case." },
          {
            code: "V010",
            text: "The switch value can be `UNKNOWN` and there is no `unknown` edge.",
          },
        ),
      ],
      extra: { keywords: ["case", "default"] },
    }),
    entry({
      anchor: "guard-skip",
      title: "Node guard and skip",
      blocks: [
        p(
          'A node may carry a `guard`: a condition checked before it runs. When it is false the node does nothing and the traversal follows its `skip` edge. Set it under "Run this node only if…" at the top of the node editor ([condition builder](edges#conditions); empty means always run); the editor offers to add the skip edge when it is missing.',
        ),
        code(`notify:
  type: INFORM
  guard: "has(ctx.contact_ok)"
  message: notice
  edges: {next: done, skip: done}`),
        mistakes({
          code: "V016",
          text: "A guard without a `skip` edge, or a `skip` edge without a guard.",
        }),
      ],
      extra: { keywords: ["guard", "skip"] },
    }),
    entry({
      anchor: "cycles",
      title: "Loops",
      blocks: [
        p(
          "An edge may lead back to an earlier node (a retry). Every cycle must pass through a bounded node: a `COLLECT` with `max_attempts`, a wait, or a counter checked by a `BRANCH` (V015). See [Bounded nodes](nodes#bounded).",
        ),
      ],
    }),
  ],
}

/** The engine's own CEL functions (the catalog adds connector functions as `<ns>.<name>`). */
export const FUNCTION_HELP = {
  count: { signature: "count(list)", text: "The number of items." },
  first: {
    signature: "first(list)",
    text: "The first item, or `UNKNOWN` for an empty or missing list.",
  },
  last: { signature: "last(list)", text: "The last item, or `UNKNOWN`." },
  sort_by: {
    signature: "sort_by(list, 'field')",
    text: "A copy sorted by the field; `UNKNOWN` when the list or a field is missing.",
  },
  pct_change: {
    signature: "pct_change(new, old)",
    text: "The percentage change; `UNKNOWN` when `old` is 0 or missing.",
  },
  within: { signature: "within(a, b, pct)", text: "True when `a` is within `pct` percent of `b`." },
  duration: {
    signature: "duration('15m')",
    text: "A duration from text: units `ms`, `s`, `m`, `h`, `d`, combinable (`1h30m`). Use it for time arithmetic: `now + duration('15m')`.",
  },
  mask: {
    signature: "mask(text, keep_last)",
    text: "A fixed-width mask plus the last `keep_last` characters (`••••4521`).",
  },
} satisfies Record<string, { signature: string; text: string }>

/** Forms the CEL language and the engine provide that are not catalog functions. */
const BUILT_IN_FORMS: string[][] = [
  [
    "`has(ctx.x.field)`",
    "Whether a field is present. `has()` of a stale value is false; use `is_fresh()` to test freshness.",
  ],
  [
    "`is_fresh(ctx.x)`",
    "Whether a ctx value is present and within its freshness window (the argument must be a ctx path). It protects a guarded read from `UNKNOWN` (V010).",
  ],
  ["`size(x)`", "Length of a string, list or map."],
  ["`list.exists(i, cond)`, `list.all(i, cond)`", "Whether some / every item matches."],
  ["`list.map(i, expr)`, `list.filter(i, cond)`", "A transformed or filtered copy."],
  ["`string(x)`, `int(x)`, `double(x)`", "Conversions."],
  ["`a ? b : c`, `&&`, `||`, `!`, `==`, `<`, `+`, `in`", "Operators, as in standard CEL."],
]

/** The "Conditions and formulas (CEL)" topic. */
export const CEL_TOPIC: HelpTopic = {
  id: "cel",
  group: "For developers",
  title: "Conditions and formulas (CEL)",
  summary:
    "Guards, mappings, keys and computed values are CEL expressions: what they can read, the functions available, and the rules they follow.",
  entries: [
    entry({
      anchor: "where",
      title: "Where expressions appear",
      blocks: [
        list(
          "Edge guards (`when`), a node `guard`, a `BRANCH` `switch`.",
          "Mappings: tool and subgraph `input`, `SET` values, `COMPLETE` `output`, policy `when` and `then`.",
          "Keys and values: `idempotency_key`, `correlate.key` (optional), `WAIT_EVENT` `key` (optional), `max_attempts`, `reason_codes`, `options`, `first`, `from`.",
        ),
        p(
          "Every CEL field in the builder is checked as you type against the unsaved document, with suggestions for ctx paths and functions.",
        ),
      ],
    }),
    entry({
      anchor: "scope",
      title: "What an expression can read",
      blocks: [
        table(
          ["Name", "What it is"],
          [
            ["`ctx.<path>`", "The current frame's context (declared slots)"],
            ["`input.<name>`", "Subgraph inputs"],
            ["`params.<name>`", "Graph parameters"],
            [
              "`turn`",
              "The customer turn that woke this visit: `turn.text`, `turn.button`, `turn.attachments`",
            ],
            ["`value`", "Inside a `COLLECT` validator: the candidate value"],
            ["`result`", "Inside a node's edge guards: that node's own output"],
            ["`item`", "Inside per-item mappings (`CHOOSE` `option_id`): the element"],
            [
              "`conversation`",
              "`id`, `channel`, `language`, `contact` (`.id`, `.mobile`, `.channel`); `UNKNOWN` without a conversation",
            ],
            ["`traversal`", "`traversal.id`: the running traversal (useful in idempotency keys)"],
            ["`now`", "The current time (injected and recorded, so replays are deterministic)"],
          ],
        ),
      ],
      extra: { keywords: ["ctx", "params", "input", "turn", "result", "item", "now"] },
    }),
    entry({
      anchor: "rules",
      title: "Rules",
      blocks: [
        list(
          'Mapped values are expressions: string literals need CEL quotes, `"\'TEXT\'"`. Numbers and booleans need none. In the builder, Text mode adds the quotes for you (see "Giving a value").',
          "A missing or stale value is `UNKNOWN`. A guard that is `UNKNOWN` follows the node's `unknown` edge; it never silently becomes false.",
          "Expressions are pure: no I/O, no randomness, no clock but `now`.",
          "`int` and `decimal` values compare by value; arithmetic stays within one type (`ctx.n + 1`, `ctx.x * 2.0`). Consequential arithmetic belongs in a tool, not in an expression.",
          "An expression nested deeper than 300 levels is a compile error (V005).",
        ),
      ],
    }),
    entry({
      anchor: "functions",
      title: "Functions",
      blocks: [
        p(
          "The functions of this engine, read from the catalog. Connector packages add their own under their namespace (`<connector>.<name>`); a graph may call them only when the connector is in `graph.connectors`.",
        ),
        { kind: "live", source: { what: "functions" } },
        p("Besides these, CEL and the engine provide:"),
        table(["Form", "Meaning"], BUILT_IN_FORMS),
        note(
          "Functions that may return `UNKNOWN` make any guard using them need an `unknown` edge (V010).",
        ),
      ],
      extra: { keywords: Object.keys(FUNCTION_HELP) },
    }),
    entry({
      anchor: "values",
      title: "Giving a value",
      blocks: [
        p(
          'Wherever a node expects a value (SET values, tool and subgraph inputs, COMPLETE outputs, the FAIL reason, EXTRACT `from`, CHOOSE "offer first", COLLECT max attempts), a small menu says how you give it:',
        ),
        table(
          ["Mode", "What you type", "What is stored"],
          [
            ["Text", "`Paid` (no quotes)", "`'Paid'` (quoted and escaped for you)"],
            ["Number", "`3`", "`3`"],
            ["Yes/No", "Yes or No", "`true` / `false`"],
            [
              "From a saved field",
              "pick `ctx.account.id` (fields of the expected type are listed)",
              "`ctx.account.id`",
            ],
            ["Parameter", "pick `max_attempts`", "`params.max_attempts`"],
            [
              "Text with fields",
              "`Customer: {{ctx.name}}` (fields in double braces; `{{ctx.note or unknown}}` shows a fallback when missing)",
              "`'Customer: ' + ctx.name`; a field that is not text is wrapped in `string()`",
            ],
            ["List of texts", "one item per line", "`['A', 'B']`"],
            [
              "Helper (lists, numbers, if/then)",
              "pick a helper and fill its blanks (below)",
              "the expression it builds",
            ],
            ["Nothing (unknown)", "nothing to type", "`UNKNOWN`: the value reads as missing"],
            ["Formula", "any CEL expression, or one from Presets", "the expression as typed"],
          ],
        ),
        table(
          ["Helper", "What is stored"],
          [
            [
              "first item of [list] (only the items where …, sorted by …, then its field …)",
              "`ctx.items[0]`, `ctx.items.filter(item, item.open)[0].id`",
            ],
            ["last item of [list]", "`last(ctx.items)`, `last(sort_by(ctx.items, 'from'))`"],
            [
              "items of [list] not already in [list]",
              "`input.all.filter(item, !(item in input.asked))`",
            ],
            ["[list] without [value]", "`ctx.tags.filter(item, item != 'spam')`"],
            ["add [value] to [list]", "`input.asked + [ctx.question]`"],
            ["number of items in [list]", "`size(ctx.items)`"],
            [
              "convert [field] to a whole number / a decimal number / text",
              "`int(ctx.rating)`, `double(x)`, `string(x)`",
            ],
            ["[number] plus [amount]", "`ctx.tries + 1`"],
            [
              "if [condition] then [value] else [value]",
              "`has(ctx.note) ? ctx.note : 'none'`; the condition comes from the [condition builder](edges#conditions), and a branch can be another if",
            ],
          ],
        ),
        p(
          "An existing graph opens each value in the mode that reads it exactly; anything else opens as a Formula. Presets next to Formula build common ones: text is not empty, length between A and B, list has exactly one item, value exists, join text (`Customer reported: {{ctx.note}}`).",
        ),
        p(
          "Durations are a number and a unit (or a parameter); HANDOFF reason codes are tags; an ACT's duplicate-prevention key is a preset (once per conversation, once per customer + type) or a custom formula.",
        ),
      ],
      extra: {
        keywords: [
          "text mode",
          "quotes",
          "presets",
          "value mode",
          "duration",
          "reason codes",
          "helper",
          "text with fields",
          "first item",
          "if then else",
          "convert",
          "list of texts",
        ],
      },
    }),
    entry({
      anchor: "examples",
      title: "Examples",
      blocks: [
        code(`count(ctx.items) == 0                         # empty list
has(ctx.profile.email)                         # field present
is_fresh(ctx.status) && ctx.status.open        # fresh and open
ctx.attempts >= params.max_attempts            # a counter limit
now < ctx.started_at + duration('15m')         # time window
'ref:' + ctx.account.id + ':' + traversal.id   # an idempotency key
first(ctx.items)                               # may be UNKNOWN`),
      ],
    }),
  ],
}

/** The template filters the engine's sandbox ships with. */
export const FILTER_HELP = {
  inr: "A number as rupees with Indian digit grouping and two decimals: `123456` → `₹1,23,456.00`. Text that is not a number is a render error.",
  date: "A date, datetime or ISO text as `27 Sep 2026`.",
  datetime: "A datetime or ISO text as `27 Sep 2026, 09:30`.",
  mask: "`••••` and the last characters (default 4; fixed width, so the length is hidden): `{{ ctx.ref | mask(4) }}`.",
  upper: "Upper case (a Jinja built-in the sandbox keeps).",
  lower: "Lower case (Jinja built-in).",
  default:
    "A value to use when the variable is undefined: `{{ ctx.note | default('none') }}` (Jinja built-in).",
  length: "The number of items or characters (Jinja built-in).",
} satisfies Record<string, string>

/** The "Message placeholders (Jinja)" topic. */
export const TEMPLATES_TOPIC: HelpTopic = {
  id: "templates",
  group: "For developers",
  title: "Message placeholders (Jinja)",
  summary:
    "What responses are written in: a restricted Jinja sandbox with a fixed set of filters, language and channel fallbacks, and strict variables.",
  entries: [
    entry({
      anchor: "scope",
      title: "What a template can read",
      blocks: [
        p(
          "`ctx`, `params`, `input`, `item` (per-item labels), `conversation`, `turn`, `traversal` and `now`, as in [CEL](cel#scope).",
        ),
        p(
          "No imports, macros or includes. The template editor (Settings → Responses) checks the text as you type and completes filters, `ctx.*` and `params.*`.",
        ),
      ],
    }),
    entry({
      anchor: "filters",
      title: "Filters",
      blocks: [
        p("The filters of this engine's sandbox, read from the catalog:"),
        { kind: "live", source: { what: "filters" } },
      ],
      extra: { keywords: Object.keys(FILTER_HELP) },
    }),
    entry({
      anchor: "fallbacks",
      title: "Languages and channels",
      blocks: [
        p(
          "A response holds text per language and per channel: `text.<language>.<channel>`. Lookup falls back from the conversation's channel to `default`, and from its language to `en`, so `en.default` is the one text every response should have.",
        ),
      ],
    }),
    entry({
      anchor: "defined",
      title: "Missing values",
      blocks: [
        p(
          "A missing variable is an error, never a blank. Test optional values with `is defined`: `{% if ctx.note is defined %}…{% endif %}`. A field that is present but null is defined, so test it with `is defined and … is not none`.",
        ),
      ],
    }),
    entry({
      anchor: "llm-phrased",
      title: "LLM_PHRASED responses",
      blocks: [
        p(
          "A model phrases the message from `instructions` and the `evidence` paths. The engine checks every number, date, amount and identifier in the phrased text against the evidence and sends the `fallback` template if any is unsupported. Both `evidence` and `fallback` are required (V011).",
        ),
      ],
    }),
    entry({
      anchor: "examples",
      title: "Examples",
      blocks: [
        code(`Hello {{ conversation.contact.channel | lower }} user.
You used {{ ctx.gpu_hours }} GPU hours up to {{ ctx.until | date }}.
{% if ctx.ref is defined %}Reference: {{ ctx.ref | mask(4) }}{% endif %}
We will try again {{ params.retry_wait }} from now.`),
        mistakes(
          {
            code: "V011",
            text: "An unknown filter, an undeclared variable, or a template that does not parse.",
          },
          {
            text: "A dialogue prompt that reads a `REALTIME` slot: prompts are rendered again on every re-ask, when the value is `UNKNOWN`.",
          },
        ),
      ],
    }),
  ],
}
