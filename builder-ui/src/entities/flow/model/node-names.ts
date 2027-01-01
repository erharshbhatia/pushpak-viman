import { asObject, type JsonObject } from "@/shared/lib/json"

/**
 * One name per node, wherever a node is shown: the card title, the panel header, target pickers,
 * the delete
 * dialog, problems, the test chat and Settings all call a node by the same name, and never by
 * its id.
 *
 * - A node the author named keeps that name (its `title`).
 * - Otherwise the name is what the card derives from what the node does (`story.ts`): a talk
 *   node from its message ("Ask: Is this the right one?"), a lookup or action from the
 *   catalog's title, a ready-made flow from its title, a wait from what it waits for.
 * - When that is only a kind of node ("Decide the path") and the id says more (`check_lock` in
 *   a stored graph), the id reads as words ("Check lock"); a builder-made id never does.
 * - Names the author did not type are unique: two derived names that collide are told apart by
 *   a meaningful id, else numbered ("Reply to the customer (2)"). An author's own names are
 *   never changed (V025 warns about duplicates).
 *
 * Pure: the canvas (cards and "↺ back to"), the editor panel, the draft pages, Settings and the
 * test chat all call these functions.
 */
import { configOf, type CardNode } from "./card-model"
import type { Forms } from "./catalog"
import { humanize } from "./ids"
import { isGeneratedId, isPlaceholderName } from "./name-words"
import { specNodes } from "./spec"
import {
  NO_VOCABULARY,
  ownTitle,
  storyDoc,
  storyOf,
  type StoryDoc,
  type StoryNode,
  type StoryVocabulary,
} from "./story"

/** A name that only says what kind of node it is: the id may say more. */
function generic(name: string): boolean {
  return isPlaceholderName(name)
}

interface BaseNameInput {
  node: StoryNode
  doc: StoryDoc
  vocabulary: StoryVocabulary
}

/** The name a node goes by before uniqueness: its own title, else derived, else its meaningful id. */
function baseName({ node, doc, vocabulary }: BaseNameInput): { name: string; own: boolean } {
  const own = ownTitle(node.config)

  if (own) return { name: own, own: true }

  const derived = storyOf({
    node: { ...node, config: { ...node.config, title: null } },
    doc,
    vocabulary,
  }).title

  if (generic(derived) && !isGeneratedId(node.id)) return { name: humanize(node.id), own: false }

  return { name: derived, own: false }
}

/** A name as two names are compared: trimmed, any case. */
function nameKey(name: string): string {
  return name.trim().toLowerCase()
}

interface NodeNamesOfInput {
  nodes: readonly StoryNode[]
  doc: StoryDoc
  vocabulary?: StoryVocabulary
}

/** Node id → its name, unique among the names the author did not type, in node order. */
export function nodeNamesOf({
  nodes,
  doc,
  vocabulary = NO_VOCABULARY,
}: NodeNamesOfInput): Map<string, string> {
  const bases = nodes.map((n) => ({ node: n, ...baseName({ node: n, doc, vocabulary }) }))
  const counts = new Map<string, number>()

  for (const b of bases) counts.set(nameKey(b.name), (counts.get(nameKey(b.name)) ?? 0) + 1)

  // A derived name shared with another node: the node's own id in words, when it means something.
  const named: typeof bases = []

  for (const b of bases) {
    if (b.own || (counts.get(nameKey(b.name)) ?? 0) < 2 || isGeneratedId(b.node.id)) {
      named.push(b)
      continue
    }

    const alias = humanize(b.node.id)

    named.push(nameKey(alias) === nameKey(b.name) ? b : { ...b, name: alias })
  }

  // Still shared: number the later ones; an author's names are never renumbered and stay taken.
  const taken = new Set(named.flatMap((b) => (b.own ? [nameKey(b.name)] : [])))
  const out = new Map<string, string>()

  for (const b of named) {
    if (b.own) {
      out.set(b.node.id, b.name)
      continue
    }

    let name = b.name

    for (let n = 2; taken.has(nameKey(name)); n++) name = `${b.name} (${n})`

    taken.add(nameKey(name))
    out.set(b.node.id, name)
  }

  return out
}

const cache = new WeakMap<JsonObject, WeakMap<StoryVocabulary, Map<string, string>>>()

/** Node id → name for a stored document (cached per document and vocabulary). */
export function specNodeNames(
  spec: JsonObject,
  vocabulary: StoryVocabulary = NO_VOCABULARY,
): Map<string, string> {
  const byVocabulary = cache.get(spec) ?? new WeakMap<StoryVocabulary, Map<string, string>>()

  cache.set(spec, byVocabulary)
  const hit = byVocabulary.get(vocabulary)

  if (hit) return hit

  const nodes: StoryNode[] = specNodes(spec).map(({ id, type, stored: config }) => ({
    id,
    type,
    config,
  }))
  const names = nodeNamesOf({ nodes, doc: storyDoc(spec, vocabulary), vocabulary })

  byVocabulary.set(vocabulary, names)

  return names
}

interface NodeNameInInput {
  spec: JsonObject | null | undefined
  id: string
  vocabulary?: StoryVocabulary
}

/** The name of node `id` in `spec`; the id in words when the document has no such node. */
export function nodeNameIn({ spec, id, vocabulary }: NodeNameInInput): string {
  const bare = id.includes("/") ? id.slice(id.lastIndexOf("/") + 1) : id

  return (spec ? specNodeNames(spec, vocabulary).get(bare) : undefined) ?? humanize(bare)
}

interface CanvasNodeNamesInInput {
  nodes: readonly CardNode[]
  doc: StoryDoc
  forms: Forms
  vocabulary?: StoryVocabulary
}

/** `canvasNodeNames` with the document already prepared for the cards. */
export function canvasNodeNamesIn({
  nodes,
  doc,
  forms,
  vocabulary = NO_VOCABULARY,
}: CanvasNodeNamesInInput): Map<string, string> {
  const story: StoryNode[] = nodes.map((n) => ({
    id: idOf(n),
    type: n.type,
    config: configOf(n, forms),
  }))
  const byId = nodeNamesOf({ nodes: story, doc, vocabulary })
  const out = new Map<string, string>()

  for (const n of nodes) {
    const name = byId.get(idOf(n))

    if (name === undefined) continue

    out.set(n.id, name)
    const label = typeof n.properties.label === "string" ? n.properties.label : ""

    if (label && !out.has(label)) out.set(label, name)
  }

  return out
}

/** The id a canvas node has (or will be saved under): its label, else its canvas id. */
function idOf(node: CardNode): string {
  const label = node.properties.label

  return typeof label === "string" && label !== "" ? label : node.id
}

/**
 * The document with every node the author did not name given its name as `title`:
 * for documents made in one go (a copy of another workflow, a template, an import), so that
 * the test chat, traces and V025 see the same names as the canvas. Named nodes and an author's
 * placeholder-free titles are kept.
 */
export function withNodeTitles(
  spec: JsonObject,
  vocabulary: StoryVocabulary = NO_VOCABULARY,
): JsonObject {
  const nodes = asObject(spec.nodes)
  const names = specNodeNames(spec, vocabulary)
  let changed = false
  const next: JsonObject = {}

  for (const [id, raw] of Object.entries(nodes)) {
    const node = asObject(raw)
    const name = names.get(id)

    if (ownTitle(node) || !name || node.title === name) {
      next[id] = raw
      continue
    }

    changed = true
    next[id] = { ...node, title: name }
  }

  return changed ? { ...spec, nodes: next } : spec
}
