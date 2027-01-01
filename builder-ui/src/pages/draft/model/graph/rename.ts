/**
 * Rename a node with every reference to it: the node's key in
 * `nodes` (order kept), every edge into it (plain `label: id`, guarded lists `[{when, to}]`,
 * switch cases, which are labels too), `entry`, `defaults.on_prompt_expired`, its stored
 * position in `layout` and its place in a saved stage (`layout.stages`), and the scenarios' node references: `expect.cursor` (a root node, no
 * frame path, not an `expect` of another `root`), and `visited` / `visit_count` in `expect`
 * and `assert` (bare ids). Frame-path forms (`sub/node`) name nodes of other graphs and stay.
 * Pure: the draft editor applies the result as a new working copy.
 */
import { hasNode, specNodes, specDefaults } from "@/entities/flow"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

import type { WorkingCopy } from "./session"

/** A valid node id: a lowercase letter, then lowercase letters, digits or `_`. */
export const NODE_ID_PATTERN = /^[a-z][a-z0-9_]*$/

interface NodeIdProblemInput {
  id: string
  taken: Iterable<string>
  current?: string
}

/** Why `id` cannot be a new node id here, or null when it can. */
export function nodeIdProblem({ id, taken, current }: NodeIdProblemInput): string | null {
  if (!NODE_ID_PATTERN.test(id))
    return "a node id is lowercase letters, digits and _ (e.g. ask_amount)"

  if (id !== current && new Set(taken).has(id)) return `a node ${id} already exists`

  return null
}

interface RenameKeyInOrderInput {
  map: JsonObject
  from: string
  to: string
}

function renameKeyInOrder({ map, from, to }: RenameKeyInOrderInput): JsonObject {
  return Object.fromEntries(Object.entries(map).map(([k, v]) => [k === from ? to : k, v]))
}

interface RetargetEdgesInput {
  edges: JsonValue | undefined
  from: string
  to: string
}

function retargetEdges({ edges, from, to }: RetargetEdgesInput): JsonValue | undefined {
  if (edges === undefined || edges === null || typeof edges !== "object" || Array.isArray(edges))
    return edges

  const out: JsonObject = {}

  for (const [label, target] of Object.entries(edges)) {
    if (target === from) out[label] = to
    else if (Array.isArray(target)) {
      out[label] = target.map((entry) => {
        const e = asObject(entry)

        return e.to === from ? { ...e, to } : entry
      })
    } else out[label] = target
  }

  return out
}

interface RenameInSpecInput {
  spec: JsonObject
  from: string
  to: string
}

/** The document with node `from` renamed to `to` and every reference rewritten. */
export function renameInSpec({ spec, from, to }: RenameInSpecInput): JsonObject {
  if (!hasNode(spec, from) || from === to) return spec

  const renamed: JsonObject = {}

  for (const { id, stored: node } of specNodes(spec)) {
    const next =
      "edges" in node
        ? { ...node, edges: retargetEdges({ edges: node.edges, from, to }) ?? null }
        : node

    renamed[id === from ? to : id] = next
  }

  const out: JsonObject = { ...spec, nodes: renamed }

  if (spec.entry === from) out.entry = to

  const defaults = specDefaults(spec)

  if (defaults.on_prompt_expired === from) out.defaults = { ...defaults, on_prompt_expired: to }

  return out
}

interface RenameInLayoutInput {
  layout: JsonObject | null
  from: string
  to: string
}

function renameInLayout({ layout, from, to }: RenameInLayoutInput): JsonObject | null {
  if (!layout) return layout

  let out = layout
  const nodes = asObject(layout.nodes)

  if (from in nodes) out = { ...out, nodes: renameKeyInOrder({ map: nodes, from, to }) }

  // A saved stage names its steps by id (`layout.stages`): the step stays in its stage.
  if (Array.isArray(layout.stages)) {
    let changed = false
    const stages = layout.stages.map((raw) => {
      const stage = asObject(raw)

      if (!Array.isArray(stage.nodes) || !stage.nodes.includes(from)) return raw

      changed = true

      return { ...stage, nodes: stage.nodes.map((id) => (id === from ? to : id)) }
    })

    if (changed) out = { ...out, stages }
  }

  return out
}

interface RenameVisitsInput {
  check: JsonObject
  from: string
  to: string
}

/** `visited` / `visit_count` of an `expect` or `assert` mapping. */
function renameVisits({ check, from, to }: RenameVisitsInput): JsonObject {
  let out = check

  if (Array.isArray(check.visited) && check.visited.includes(from)) {
    out = { ...out, visited: check.visited.map((v) => (v === from ? to : v)) }
  }

  const counts = check.visit_count

  if (counts && typeof counts === "object" && !Array.isArray(counts) && from in counts) {
    out = { ...out, visit_count: renameKeyInOrder({ map: counts, from, to }) }
  }

  return out
}

interface RenameInScenarioInput {
  scenario: JsonValue
  from: string
  to: string
}

function renameInScenario({ scenario, from, to }: RenameInScenarioInput): JsonValue {
  const s = asObject(scenario)

  if (Object.keys(s).length === 0) return scenario

  let out: JsonObject = s

  if (Array.isArray(s.script)) {
    out = {
      ...out,
      script: s.script.map((entry) => {
        const e = asObject(entry)

        if (
          !("expect" in e) ||
          typeof e.expect !== "object" ||
          e.expect === null ||
          Array.isArray(e.expect)
        ) {
          return entry
        }

        let expect = renameVisits({ check: e.expect, from, to })

        if (expect.cursor === from && expect.root === undefined) expect = { ...expect, cursor: to }

        return expect === e.expect ? entry : { ...e, expect }
      }),
    }
  }

  if (s.assert && typeof s.assert === "object" && !Array.isArray(s.assert)) {
    const assert = renameVisits({ check: s.assert, from, to })

    if (assert !== s.assert) out = { ...out, assert }
  }

  return out
}

interface RenameNodeInput {
  copy: WorkingCopy
  from: string
  to: string
}

/** The working copy (document, layout, scenarios) with node `from` renamed to `to`. */
export function renameNode({ copy, from, to }: RenameNodeInput): WorkingCopy {
  if (from === to || !hasNode(copy.spec, from)) return copy

  return {
    spec: renameInSpec({ spec: copy.spec, from, to }),
    layout: renameInLayout({ layout: copy.layout, from, to }),
    scenarios: copy.scenarios.map((s) => renameInScenario({ scenario: s, from, to })),
  }
}

/*
 * Renaming a graph-level name from Settings: a context slot, param,
 * response, local type, policy or prompt is renamed with every reference to it, as a node
 * rename is. The document is unchanged when `from` is not declared or `to` is empty or taken.
 */

/** The kinds of graph-level names Settings can rename. */
export type SettingsName = "context" | "params" | "responses" | "types" | "policies" | "prompts"

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")

interface PathPatternInput {
  root: string
  name: string
}

/** `<root>.<name>` as the start of a path (then the end, `.`, `[`, or any non-word character). */
function pathPattern({ root, name }: PathPatternInput): RegExp {
  return new RegExp(
    `(?<![A-Za-z0-9_.])${escapeRegExp(root)}\\.${escapeRegExp(name)}(?![A-Za-z0-9_])`,
    "g",
  )
}

interface MapTextInput {
  value: JsonValue
  map: (text: string) => string
  keys: boolean
}

/** Every string (and, with `keys`, every object key) of `value` mapped through `map`. */
function mapText({ value, map, keys }: MapTextInput): JsonValue {
  if (typeof value === "string") return map(value)

  if (Array.isArray(value)) return value.map((v) => mapText({ value: v, map, keys }))

  if (value !== null && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value).map(([k, v]) => [keys ? map(k) : k, mapText({ value: v, map, keys })]),
    )
  }

  return value
}

interface RewriteSectionsInput {
  spec: JsonObject
  map: (text: string) => string
  keep: string | null
}

/** `spec` with `map` applied to the text of every section but the header and `keep` (node keys too). */
function rewriteSections({ spec, map, keep }: RewriteSectionsInput): JsonObject {
  return Object.fromEntries(
    Object.entries(spec).map(([key, value]) =>
      key === "graph" || key === keep
        ? [key, value]
        : [key, mapText({ value, map, keys: key === "nodes" })],
    ),
  )
}

/** The fields of a node that name a response (graph-format §8; EXTRACT's `prompt` names a prompt). */
function responseFields(type: JsonValue | undefined): readonly string[] {
  const common = ["message", "summary", "customer_message", "option_label", "choice_labels"]

  return type === "EXTRACT" ? common : [...common, "prompt"]
}

interface RenameResponseRefsInput {
  node: JsonObject
  from: string
  to: string
}

function renameResponseRefs({ node, from, to }: RenameResponseRefsInput): JsonObject {
  const out: JsonObject = { ...node }

  for (const field of responseFields(node.type)) if (out[field] === from) out[field] = to

  if (Array.isArray(node.extra_options)) {
    out.extra_options = node.extra_options.map((raw) => {
      const option = asObject(raw)

      return option.label === from ? { ...option, label: to } : raw
    })
  }

  const retries = node.retry_prompts

  if (retries && typeof retries === "object" && !Array.isArray(retries)) {
    out.retry_prompts = Object.fromEntries(
      Object.entries(retries).map(([k, v]) => [k, v === from ? to : v]),
    )
  }

  return out
}

interface RenameNamedRefsInput {
  node: JsonObject
  kind: "policies" | "prompts"
  from: string
  to: string
}

function renameNamedRefs({ node, kind, from, to }: RenameNamedRefsInput): JsonObject {
  if (kind === "policies")
    return node.type === "DECIDE" && node.policy === from ? { ...node, policy: to } : node

  if (node.type === "EXTRACT" && node.prompt === from) return { ...node, prompt: to }

  if (node.type === "AGENT" && node.goal === from) return { ...node, goal: to }

  return node
}

function mapNodes(spec: JsonObject, map: (node: JsonObject) => JsonObject): JsonObject {
  if (spec.nodes === undefined) return spec

  return {
    ...spec,
    nodes: Object.fromEntries(specNodes(spec).map(({ id, stored }) => [id, map(stored)])),
  }
}

interface RenameCollectSlotInput {
  node: JsonObject
  from: string
  to: string
}

/** A COLLECT's own slot name follows the context slot it saves to. */
function renameCollectSlot({ node, from, to }: RenameCollectSlotInput): JsonObject {
  const slot = asObject(node.slot)

  if (node.type !== "COLLECT" || slot.name !== from || node.save_as !== `ctx.${to}`) return node

  return { ...node, slot: { ...slot, name: to } }
}

interface RenameSettingsNameInput {
  spec: JsonObject
  kind: SettingsName
  from: string
  to: string
}

/**
 * The document with the Settings name `from` (of `kind`) renamed to `to`: its key (position
 * kept) and every reference: `ctx.<slot>` and `params.<name>` in every expression, template,
 * evidence list and SET target; `local.<Type>` in every type; a response, policy or prompt
 * wherever a node names it.
 */
export function renameSettingsName({ spec, kind, from, to }: RenameSettingsNameInput): JsonObject {
  const section = asObject(spec[kind])

  if (from === to || !(from in section) || to in section || to === "") return spec

  const renamed: JsonObject = { ...spec, [kind]: renameKeyInOrder({ map: section, from, to }) }

  switch (kind) {
    case "context": {
      const pattern = pathPattern({ root: "ctx", name: from })
      const next = rewriteSections({
        spec: renamed,
        map: (text) => text.replace(pattern, `ctx.${to}`),
        keep: kind,
      })

      return mapNodes(next, (node) => renameCollectSlot({ node, from, to }))
    }

    case "params": {
      const pattern = pathPattern({ root: "params", name: from })

      return rewriteSections({
        spec: renamed,
        map: (text) => text.replace(pattern, `params.${to}`),
        keep: kind,
      })
    }

    case "types": {
      const pattern = pathPattern({ root: "local", name: from })

      return rewriteSections({
        spec: renamed,
        map: (text) => text.replace(pattern, `local.${to}`),
        keep: null,
      })
    }

    case "responses":
      return mapNodes(renamed, (node) => renameResponseRefs({ node, from, to }))
    case "policies":
    case "prompts":
      // Wherever a node names one.
      return mapNodes(renamed, (node) => renameNamedRefs({ node, kind, from, to }))
    default:
      return unreachable(kind)
  }
}
