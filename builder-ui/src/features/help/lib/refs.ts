import { defined } from "@/shared/lib/defined"

/**
 * Where each part of the builder points its "?": topic ids and anchors by
 * convention, and the `/help` links built from them. This module holds no help text, so the
 * panels and editors can import it without pulling the guide into their bundles (the guide
 * loads lazily). `features/help/model/content` resolves these refs; a unit test checks that every ref the
 * app builds lands on an entry.
 */
import type { HelpRef } from "../model/types"

/** Node fields every node type has; their help lives on the `nodes` topic. */
const COMMON_NODE_FIELDS = new Set(["title", "description", "timeout", "guard"])

/**
 * Keys of every node config that are not the type's own fields (the common fields, `type`,
 * `edges`).
 */
export const COMMON_NODE_KEYS: ReadonlySet<string> = new Set([
  "type",
  "edges",
  ...COMMON_NODE_FIELDS,
])

/** The ids of the guide's fixed topics. */
export const TOPICS = {
  start: "start",
  /** Task-first guides: build, try, test, go live, undo. */
  tasks: "tasks",
  concepts: "concepts",
  nodes: "nodes",
  edges: "edges",
  cel: "cel",
  templates: "templates",
  scenarios: "scenarios",
  publish: "publish",
  validation: "validation",
  glossary: "glossary",
  connections: "connections",
  /** Live web chat: chatting as a customer, saving and sharing. */
  liveChat: "live-chat",
  /** Conversations: every stored chat. */
  conversations: "conversations",
} as const

/** `section-<key>`: one topic per graph-level section (`graph`, `intents`, … `requires`). */
export function sectionTopic(section: string): string {
  return `section-${section}`
}

/** `node-<type>`: one topic per node type, e.g. `node-wait-event` for `WAIT_EVENT`. */
export function nodeTopic(type: string): string {
  return `node-${type.toLowerCase().replace(/_/g, "-")}`
}

/**
 * The anchor of an edge label on its node type's topic: `edge.<label>`, or `edge.<prefix>` for
 * dotted labels.
 */
export function edgeAnchor(label: string): string {
  const dot = label.indexOf(".")

  return `edge.${dot > 0 ? label.slice(0, dot) : label}`
}

interface NodeFieldInput {
  type: string
  base: readonly (string | number)[]
  path: readonly (string | number)[]
}

interface TopicInput {
  topic: string
  anchor?: string
}

interface SectionInput {
  section: string
  field?: string
}

interface NodeInput {
  type: string
  anchor?: string
}

interface EdgeLabelInput {
  type: string
  label: string
}

/** Builds the help ref for each part of the builder that has a "?". */
export const helpRef = {
  suggestions: (): HelpRef => helpRef.topic({ topic: TOPICS.scenarios, anchor: "suggestions" }),
  coverage: (): HelpRef => helpRef.topic({ topic: TOPICS.scenarios, anchor: "coverage" }),
  customers: (): HelpRef => helpRef.topic({ topic: TOPICS.scenarios, anchor: "customers" }),
  topic: ({ topic, anchor }: TopicInput): HelpRef =>
    anchor === undefined ? { topic } : { topic, anchor },
  section: ({ section, field }: SectionInput): HelpRef =>
    helpRef.topic({ topic: sectionTopic(section), anchor: field }),
  node: ({ type, anchor }: NodeInput): HelpRef => helpRef.topic({ topic: nodeTopic(type), anchor }),
  /**
   * A field of a node editor: `base` is where the field's object sits in the node config (`[]`,
   * `['slot']`, `['calls', '<call>']`), `path` the field inside it. Map keys and list indexes
   * in `base` are dropped: every call of a FETCH shares the help of `calls.tool`.
   */
  nodeField: ({ type, base, path }: NodeFieldInput): HelpRef => {
    const name = (base.length > 0 ? [defined(base[0], "base[0]"), ...path] : [...path]).map(String)

    if (COMMON_NODE_FIELDS.has(name[0] ?? ""))
      return helpRef.topic({ topic: TOPICS.nodes, anchor: name.join(".") })

    return helpRef.node({ type, anchor: name.join(".") })
  },
  /** An outgoing edge label of a node of `type` (common labels resolve to the edges topic). */
  edgeLabel: ({ type, label }: EdgeLabelInput): HelpRef =>
    helpRef.node({ type, anchor: edgeAnchor(label) }),
  /** A validation diagnostic code (`V005`, `B002`, `SCENARIO`). */
  code: (code: string): HelpRef => helpRef.topic({ topic: TOPICS.validation, anchor: code }),
  /** An API refusal or problem code (`CHECK_MISSING`, `CONFLICT`, …). */
  refusal: (code: string): HelpRef =>
    helpRef.topic({ topic: TOPICS.publish, anchor: `refusal.${code}` }),
}

/** The guide's address of `ref`: `/help/<topic>` plus `#<anchor>`. */
export function helpHref(ref: HelpRef): string {
  const base = `/help/${encodeURIComponent(ref.topic)}`

  return ref.anchor ? `${base}#${encodeURIComponent(ref.anchor)}` : base
}
