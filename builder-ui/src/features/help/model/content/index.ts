/**
 * The help registry (engineering-standards rule 4): every topic, keyed by id, and the lookup
 * of a `HelpRef` (topic + anchor) to the entry it names. Adding a topic is one entry in
 * `HELP_TOPICS`. This module and everything it imports load only with the guide or the help
 * drawer (both lazy), never with the app's first page.
 */

import { TOPICS } from "../../lib/refs"
import type { HelpEntry, HelpRef, HelpTopic } from "../types"
import { TOPIC_GROUPS, type TopicGroup } from "../types"
import { CONVERSATIONS_TOPIC, LIVE_CHAT_TOPIC } from "./chats"
import { CONCEPTS, START } from "./concepts"
import { CONNECTIONS_TOPIC } from "./connections"
import { CEL_TOPIC, EDGES_TOPIC, TEMPLATES_TOPIC } from "./expressions"
import { NODE_TOPICS, NODES_TOPIC } from "./nodes"
import { GLOSSARY_TOPIC, VALIDATION_TOPIC } from "./reference"
import { SECTION_TOPICS } from "./sections"
import { TASKS_TOPIC } from "./tasks"
import { PUBLISH_TOPIC, SCENARIOS_TOPIC } from "./testing"

/** Every topic of the guide, in table-of-contents order. */
export const HELP_TOPICS: readonly HelpTopic[] = [
  TASKS_TOPIC,
  START,
  CONCEPTS,
  ...SECTION_TOPICS,
  NODES_TOPIC,
  ...NODE_TOPICS,
  EDGES_TOPIC,
  CEL_TOPIC,
  TEMPLATES_TOPIC,
  SCENARIOS_TOPIC,
  PUBLISH_TOPIC,
  LIVE_CHAT_TOPIC,
  CONVERSATIONS_TOPIC,
  VALIDATION_TOPIC,
  CONNECTIONS_TOPIC,
  GLOSSARY_TOPIC,
]

const BY_ID: ReadonlyMap<string, HelpTopic> = new Map(HELP_TOPICS.map((t) => [t.id, t]))

export function findTopic(id: string): HelpTopic | undefined {
  return BY_ID.get(id)
}

/** Topics by table-of-contents group, in group order. */
export function topicsByGroup(): { group: TopicGroup; topics: HelpTopic[] }[] {
  return TOPIC_GROUPS.map((group) => ({
    group,
    topics: HELP_TOPICS.filter((t) => t.group === group),
  }))
}

/** Where a help ref lands: its topic, the entry if any, and whether that is the exact one. */
export interface Resolved {
  topic: HelpTopic
  /** The entry the ref lands on (none: the topic as a whole). */
  entry?: HelpEntry
  /** True when the ref's anchor itself was found (not a fallback). */
  exact: boolean
}

function entryOf(topic: HelpTopic, anchor: string): HelpEntry | undefined {
  return topic.entries.find((e) => e.anchor === anchor)
}

/**
 * The entry `ref` names. Fallbacks, so a "?" always lands somewhere useful: an edge label a
 * node type does not document itself (`edge.error`, a SUBGRAPH outcome, a switch value) goes
 * to the common label on the edges topic, else to the topic's own `edges` entry; a nested
 * field (`calls.tool`) to its parent (`calls`); anything else to the topic.
 */
export function resolveRef(ref: HelpRef): Resolved | null {
  const topic = BY_ID.get(ref.topic)

  if (!topic) return null

  if (!ref.anchor) return { topic, exact: true }

  const exact = entryOf(topic, ref.anchor)

  if (exact) return { topic, entry: exact, exact: true }

  if (ref.anchor.startsWith("edge.")) {
    const edges = BY_ID.get(TOPICS.edges)
    const common = edges && entryOf(edges, `label.${ref.anchor.slice("edge.".length)}`)

    if (edges && common) return { topic: edges, entry: common, exact: false }

    const own = entryOf(topic, "edges")

    if (own) return { topic, entry: own, exact: false }
  }

  const dot = ref.anchor.lastIndexOf(".")

  if (dot > 0) {
    const parent = resolveRef({ topic: ref.topic, anchor: ref.anchor.slice(0, dot) })

    if (parent?.entry) return { ...parent, exact: false }
  }

  return { topic, exact: false }
}

/** The level-3 entries under the level-2 entry `anchor` of `topic` (its fields or items). */
export function childrenOf(topic: HelpTopic, anchor: string): HelpEntry[] {
  const start = topic.entries.findIndex((e) => e.anchor === anchor)

  if (start < 0 || topic.entries[start]?.level !== 2) return []

  const children: HelpEntry[] = []

  for (const next of topic.entries.slice(start + 1)) {
    if (next.level === 2) break

    children.push(next)
  }

  return children
}
