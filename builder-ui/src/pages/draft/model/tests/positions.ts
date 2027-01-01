/**
 * Where a scenario is in the graph, worked out from the draft: every node a cursor
 * can name, as frame paths (`confirm_restart`, `find_account/confirm_one`: graph ids of the
 * frames below the root, then the node id, graph-format §12), built from the draft's spec and
 * the subgraph versions its `SUBGRAPH` nodes pin; the buttons the node at a script position
 * offers (CONFIRM yes/no, CHOOSE fixed choices and extra options, the intent menu); and the
 * names the expect and assert forms pick from (context slots, tool operations, policies and
 * rules, outcomes, edge labels). Pure: specs in, lists out. When something cannot be worked
 * out (a pin not loaded, data-driven choices), the answer says so and the form falls back to
 * free text.
 */

import { agentTools, humanize, specNodes, specContext, specHeader } from "@/entities/flow"
import { typedText } from "@/entities/scenario"
import { defined } from "@/shared/lib/defined"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"

/** A pinned graph reference `graph_id@version` (V012: SUBGRAPH nodes always pin). */
export interface Pin {
  graphId: string
  version: number
}

/** The pin a `graph_id@version` text names, or null when it is not one. */
export function parsePin(text: JsonValue | undefined): Pin | null {
  if (typeof text !== "string") return null

  const match = /^([a-z][a-z0-9_]*)@(\d+)$/.exec(text)

  return match ? { graphId: defined(match[1], "match[1]"), version: Number(match[2]) } : null
}

/** A pin's `graph_id@version` text, the key its version is loaded and found by. */
export const pinKey = (pin: Pin): string => `${pin.graphId}@${pin.version}`

const textOf = (v: JsonValue | undefined): string => (typeof v === "string" ? v : "")

/** One node as a cursor names it. */
export interface FrameNode {
  /** Frame path: `node`, `sub/node`, `sub/subsub/node`. */
  path: string
  /** Graph id the node belongs to. */
  graphId: string
  nodeId: string
  node: JsonObject
}

/** A graph spec by pin, or undefined while it is not loaded. */
export type SpecLookup = (pin: Pin) => JsonObject | undefined

/** How deep subgraphs are expanded (graph references are acyclic, V012; this is a guard). */
const MAX_DEPTH = 6

interface FrameNodesInput {
  spec: JsonObject
  lookup: SpecLookup
  missing?: Set<string>
  prefix?: string
  stack?: readonly string[]
}

/**
 * Every node of `spec` and of the subgraphs it pins, as frame paths below `prefix`. A pin that
 * `lookup` does not know yet is reported through `missing` (the caller loads it and asks again).
 * A path reached twice (two SUBGRAPH nodes pin the same graph) is listed once.
 */
export function frameNodes({
  spec,
  lookup,
  missing = new Set(),
  prefix = "",
  stack = [],
}: FrameNodesInput): FrameNode[] {
  const graphId = textOf(specHeader(spec).stored.id)
  const out: FrameNode[] = []

  for (const { id: nodeId, stored: node } of specNodes(spec)) {
    out.push({ path: `${prefix}${nodeId}`, graphId, nodeId, node })

    if (node.type !== "SUBGRAPH") continue

    const pin = parsePin(node.graph)

    if (!pin || stack.includes(pin.graphId) || stack.length >= MAX_DEPTH) continue

    const sub = lookup(pin)

    if (sub)
      out.push(
        ...frameNodes({
          spec: sub,
          lookup,
          missing,
          prefix: `${prefix}${pin.graphId}/`,
          stack: [...stack, graphId],
        }),
      )
    else missing.add(pinKey(pin))
  }

  return dedupe(out)
}

function dedupe(nodes: FrameNode[]): FrameNode[] {
  const seen = new Set<string>()

  return nodes.filter((n) => (seen.has(n.path) ? false : (seen.add(n.path), true)))
}

/** Pins reachable from `spec` that `lookup` does not know yet. */
export function missingPins(spec: JsonObject, lookup: SpecLookup): string[] {
  const missing = new Set<string>()

  frameNodes({ spec, lookup, missing })

  return [...missing].toSorted()
}

/** Whether the frame tree `nodes` enters graph `graphId` at some depth (a host of that subgraph). */
export function pinsGraph(nodes: readonly FrameNode[], graphId: string): boolean {
  return nodes.some((n) => n.path.split("/").slice(0, -1).includes(graphId))
}

/** The frame trees a scenario of graph `graphId` can be in, in lookup order. */
export interface ScenarioIndexes {
  /** The draft's own tree. */
  own: FrameNode[]
  /** Trees of the root graphs that enter `graphId` (where a subgraph's scenarios run). */
  hosts: FrameNode[][]
  /** Lookup order: own, hosts, the other roots (a scenario can move to another root, X1). */
  indexes: FrameNode[][]
}

interface ScenarioIndexesInput {
  spec: JsonObject
  roots: readonly JsonObject[]
  lookup: SpecLookup
}

/** The frame trees a scenario's cursors are looked up in: the draft's, its hosts', then the other roots. */
export function scenarioIndexes({ spec, roots, lookup }: ScenarioIndexesInput): ScenarioIndexes {
  const graphId = textOf(specHeader(spec).stored.id)
  const own = frameNodes({ spec, lookup })
  const trees = roots.map((root) => frameNodes({ spec: root, lookup }))
  const hosts: FrameNode[][] = []
  const others: FrameNode[][] = []

  for (const tree of trees) (pinsGraph(tree, graphId) ? hosts : others).push(tree)

  // Started directly (`input:`), a reusable part runs under its own name, as a host's frame would.
  const alone =
    hosts.length === 0 && specHeader(spec).stored.kind === "SUBGRAPH"
      ? [own.map((node) => ({ ...node, path: `${graphId}/${node.path}` }))]
      : []

  return { own, hosts, indexes: [own, ...hosts, ...others, ...alone] }
}

/**
 * The node a cursor names: an exact frame path first, then a path that ends with it (a bare
 * `ask_rating` or `collect_feedback/ask_rating` written in a subgraph's own scenarios).
 */
export function resolveCursor(
  cursor: string,
  indexes: readonly (readonly FrameNode[])[],
): FrameNode | null {
  for (const nodes of indexes) {
    const exact = nodes.find((n) => n.path === cursor)

    if (exact) return exact
  }

  for (const nodes of indexes) {
    const suffix = nodes.find((n) => n.path.endsWith(`/${cursor}`))

    if (suffix) return suffix
  }

  return null
}

/** A button the customer can tap: its id (what the scenario sends) and what the customer sees. */
export interface ButtonOption {
  id: string
  label: string
}

/**
 * The buttons a node offers. `open` is true when there may be others (CHOOSE over data: the
 * option ids come from ctx at run time), so free text stays possible. Null: the node takes no
 * taps, or its type is unknown here.
 */
export interface Buttons {
  options: ButtonOption[]
  open: boolean
}

/** The buttons a node offers a tap, and whether free text stays possible. */
export function buttonsOf(node: JsonObject): Buttons | null {
  if (node.type === "CONFIRM")
    return {
      options: [
        { id: "yes", label: "Yes" },
        { id: "no", label: "No" },
      ],
      open: false,
    }

  if (node.type !== "CHOOSE") return null

  const fixed = Array.isArray(node.choices)
    ? node.choices.flatMap((id) => (typeof id === "string" ? [{ id, label: humanize(id) }] : []))
    : []
  const extra = (Array.isArray(node.extra_options) ? node.extra_options : []).flatMap((o) => {
    const id = asObject(o).id

    // `label` names a response, not the words: the id in words is what the author recognises.
    return typeof id === "string" ? [{ id, label: `${humanize(id)} (extra option)` }] : []
  })

  return { options: [...fixed, ...extra], open: !Array.isArray(node.choices) }
}

/**
 * The topic-menu buttons that start this root graph: one per intent it declares with a menu
 * button (`intents[].buttons`). The menu is shown after the customer says "menu" (or after
 * unclear turns); its button ids are the intent ids (`RESTART_INSTANCE`), which is what a tap sends.
 */
export function intentButtons(spec: JsonObject): ButtonOption[] {
  const intents = Array.isArray(spec.intents) ? spec.intents : []

  return intents.flatMap((raw) => {
    const intent = asObject(raw)
    const id = textOf(intent.id)
    const listed = Array.isArray(intent.buttons) && intent.buttons.length > 0

    return id && listed ? [{ id, label: `${humanize(id)} (from the menu)` }] : []
  })
}

/**
 * The cursor in effect before script entry `index`: the cursor of the last `expect` before it
 * that reads the current traversal (an `expect` with `root` reads another one). Null at the
 * start of the scenario or when no earlier `expect` names a cursor.
 */
export function cursorBefore(script: readonly JsonValue[], index: number): string | null {
  for (let i = Math.min(index, script.length) - 1; i >= 0; i--) {
    const expect = asObject(asObject(script[i]).expect)

    if (expect.root !== undefined) continue

    if (typeof expect.cursor === "string" && expect.cursor) return expect.cursor
  }

  return null
}

/** Texts that show the topic menu (engine `dispatch.menu_keywords` defaults). */
export const MENU_WORDS = ["menu", "main menu", "help", "start over", "options"] as const

/** Whether the customer asked for the menu since the last `expect` with a cursor, before `index`. */
export function menuRequestedBefore(script: readonly JsonValue[], index: number): boolean {
  for (let i = Math.min(index, script.length) - 1; i >= 0; i--) {
    const entry = asObject(script[i])
    const expect = asObject(entry.expect)

    if (expect.root === undefined && typeof expect.cursor === "string" && expect.cursor)
      return false

    if (isOneOf(MENU_WORDS, typedText(entry.user)?.trim().toLowerCase())) return true
  }

  return false
}

/** What a "taps" entry can offer at a position. */
export interface TapChoices {
  /** The node the position names, when it is known. */
  at: FrameNode | null
  /** The cursor text the position came from (null: start of the scenario, or the topic menu). */
  cursor: string | null
  /** The customer asked for the topic menu just before. */
  menu: boolean
  buttons: ButtonOption[]
  /** False when the buttons are the whole list; true when free text must stay possible. */
  open: boolean
}

interface TapChoicesInput {
  script: readonly JsonValue[]
  index: number
  indexes: readonly (readonly FrameNode[])[]
  menu: readonly ButtonOption[]
}

/** What a tap at this point of the script can press, found from the position before it. */
export function tapChoices({ script, index, indexes, menu }: TapChoicesInput): TapChoices {
  // The menu lists the topics of every root graph; this graph knows only its own, so it stays open.
  if (menuRequestedBefore(script, index))
    return { at: null, cursor: null, menu: true, buttons: [...menu], open: true }

  const cursor = cursorBefore(script, index)

  if (cursor === null) return { at: null, cursor, menu: false, buttons: [...menu], open: true }

  const at = resolveCursor(cursor, indexes)
  const offered = at ? buttonsOf(at.node) : null

  if (!offered) return { at, cursor, menu: false, buttons: [...menu], open: true }

  // An input since that expect may have moved the cursor: the list is a guess, so typing stays possible.
  const open = offered.open || inputSinceCursor(script, index)

  return { at, cursor, menu: false, buttons: offered.options, open }
}

const INPUT_KINDS = new Set(["user", "event", "advance", "contact"])

/** Whether an input entry (user, event, advance, contact) lies between the last cursor `expect` and `index`. */
export function inputSinceCursor(script: readonly JsonValue[], index: number): boolean {
  for (let i = Math.min(index, script.length) - 1; i >= 0; i--) {
    const entry = asObject(script[i])
    const expect = asObject(entry.expect)

    if (expect.root === undefined && typeof expect.cursor === "string" && expect.cursor)
      return false

    if (Object.keys(entry).some((k) => INPUT_KINDS.has(k))) return true
  }

  return false
}

/** Context slot names and types of `specs` (first declaration wins). */
export function contextSlots(specs: readonly JsonObject[]): Map<string, string> {
  const slots = new Map<string, string>()

  for (const spec of specs)
    for (const [name, raw] of Object.entries(specContext(spec))) {
      const type = asObject(raw).type

      if (!slots.has(name)) slots.set(name, typeof type === "string" ? type : "")
    }

  return slots
}

/** The ways a saved value can be typed in the form. */
export const VALUE_KINDS = ["text", "number", "bool"] as const

export type ValueKind = (typeof VALUE_KINDS)[number]

/** The value kind of a slot type (`int`, `decimal` → number; `bool` → yes/no; else text). */
export function kindOfType(type: string | undefined): ValueKind {
  if (!type) return "text"

  if (/^(int|decimal|float|number)$/.test(type)) return "number"

  if (type === "bool") return "bool"

  return "text"
}

/** The values of an `enum[A, B]` slot type, else []. */
export function enumValues(type: string | undefined): string[] {
  const match = /^enum\[(.*)\]$/.exec(type ?? "")

  return match
    ? defined(match[1], "match[1]")
        .split(",")
        .flatMap((v) => {
          const value = v.trim()

          return value ? [value] : []
        })
    : []
}

/** The slot type a ctx path reads: only a top-level slot (`method`) has a declared type here. */
export function slotTypeOf(path: string, slots: ReadonlyMap<string, string>): string | undefined {
  const bare = path.startsWith("ctx.") ? path.slice(4) : path

  return bare.includes(".") ? undefined : slots.get(bare)
}

/** Tool operations the nodes call (ACT `tool`, FETCH `calls.*.tool`, AGENT `tools`), sorted. */
export function toolOperations(nodes: readonly FrameNode[]): string[] {
  const tools = new Set<string>()

  for (const { node } of nodes) {
    if (typeof node.tool === "string") tools.add(node.tool)

    for (const { name } of agentTools(node.tools)) tools.add(name)

    for (const call of Object.values(asObject(node.calls))) {
      const tool = asObject(call).tool

      if (typeof tool === "string") tools.add(tool)
    }
  }

  return [...tools].toSorted()
}

/** Policy id → its rule ids, over `specs`. */
export function policyRules(specs: readonly JsonObject[]): Map<string, string[]> {
  const out = new Map<string, string[]>()

  for (const spec of specs)
    for (const [id, raw] of Object.entries(asObject(spec.policies))) {
      if (out.has(id)) continue

      const listed = asObject(raw).rules
      const rules = Array.isArray(listed) ? listed : []

      out.set(
        id,
        rules.flatMap((r) => {
          const rule = asObject(r).id

          return typeof rule === "string" ? [rule] : []
        }),
      )
    }

  return out
}

/** Outcome codes of a graph: its interface outcomes and its COMPLETE nodes' outcomes. */
export function outcomesOf(spec: JsonObject): string[] {
  const declared = asObject(spec.interface).outcomes
  const out = new Set<string>(
    Array.isArray(declared) ? declared.filter((o): o is string => typeof o === "string") : [],
  )

  for (const { type, outcome } of specNodes(spec)) {
    if (type === "COMPLETE" && outcome !== null) out.add(outcome)
  }

  return [...out].toSorted()
}

/** Edge labels used by the nodes (for `last_edge`), sorted. */
export function edgeLabels(nodes: readonly FrameNode[]): string[] {
  const labels = new Set<string>()

  for (const { node } of nodes)
    for (const label of Object.keys(asObject(node.edges))) labels.add(label)

  return [...labels].toSorted()
}
