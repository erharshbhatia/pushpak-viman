/**
 * Three-way merge of a draft's working copy: when a save is refused
 * because someone saved the draft in between, the author's edits (`mine`, against `base`, the
 * revision they loaded) and the other save (`theirs`) are combined field by field. Only a field
 * both sides changed differently is a conflict; everything else is kept from whichever side
 * changed it, so two people editing different nodes never have to throw work away.
 *
 * - Objects merge key by key, recursively (the spec's sections, nodes, a node's fields).
 * - Lists whose items all carry a unique string `id` (the scenarios, intents) merge item by
 *   item by id; other lists are one value.
 * - Positions (`layout`) never ask: on a clash the author's own positions win.
 *
 * The result holds both resolutions of the conflicts (`mine` and `theirs` win on them), so the
 * editor can save either without merging again. Pure.
 */
import { humanize, nodeName } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"

import type { WorkingCopy } from "./graph/session"

/** The merged copy, once with each side winning the conflicts, and the conflicts' paths. */
export interface MergeResult {
  /** Fields both sides changed differently, as paths (`spec.nodes.ask.message`, `scenarios[S1]`). */
  conflicts: string[]
  /** The merge with the author's value on each conflict. */
  mine: WorkingCopy
  /** The merge with the other save's value on each conflict. */
  theirs: WorkingCopy
}

type Value = JsonValue | undefined
const same = (a: Value, b: Value) =>
  a === undefined || b === undefined ? a === b : canonical(a) === canonical(b)
const isObject = (v: Value): v is JsonObject =>
  v !== null && typeof v === "object" && !Array.isArray(v)

function idsOf(list: Value): string[] | null {
  if (!Array.isArray(list)) return null

  const ids: string[] = []

  for (const item of list) {
    if (!isObject(item) || typeof item.id !== "string") return null

    ids.push(item.id)
  }

  return new Set(ids).size === ids.length ? ids : null
}

/** The items of a list `idsOf` accepted, by id. */
function byId(list: Value): Map<string, JsonObject> {
  const out = new Map<string, JsonObject>()

  if (!Array.isArray(list)) return out

  for (const item of list) {
    if (isObject(item) && typeof item.id === "string") out.set(item.id, item)
  }

  return out
}

interface Merged {
  mine: Value
  theirs: Value
}

interface MergeInput {
  base: Value
  mine: Value
  theirs: Value
  path: string
  conflicts: string[]
  quiet: boolean
}

function merge({ base, mine, theirs, path, conflicts, quiet }: MergeInput): Merged {
  if (same(mine, theirs)) return { mine, theirs: mine }

  if (same(base, mine)) return { mine: theirs, theirs }

  if (same(base, theirs)) return { mine, theirs: mine }

  if (isObject(mine) && isObject(theirs)) {
    const b = isObject(base) ? base : {}
    const outMine: JsonObject = {}
    const outTheirs: JsonObject = {}

    // Their key order first (the stored draft), then keys only the author added.
    for (const key of new Set([...Object.keys(theirs), ...Object.keys(mine)])) {
      const m = merge({
        base: b[key],
        mine: mine[key],
        theirs: theirs[key],
        path: path ? `${path}.${key}` : key,
        conflicts,
        quiet,
      })

      if (m.mine !== undefined) outMine[key] = m.mine

      if (m.theirs !== undefined) outTheirs[key] = m.theirs
    }

    return { mine: outMine, theirs: outTheirs }
  }

  const mineIds = idsOf(mine)
  const theirIds = idsOf(theirs)

  if (mineIds && theirIds && (base === undefined || idsOf(base))) {
    const b = base === undefined ? new Map<string, JsonObject>() : byId(base)
    const m = byId(mine)
    const t = byId(theirs)
    const outMine: JsonValue[] = []
    const outTheirs: JsonValue[] = []

    for (const id of new Set([...theirIds, ...mineIds])) {
      const r = merge({
        base: b.get(id),
        mine: m.get(id),
        theirs: t.get(id),
        path: `${path}[${id}]`,
        conflicts,
        quiet,
      })

      if (r.mine !== undefined) outMine.push(r.mine)

      if (r.theirs !== undefined) outTheirs.push(r.theirs)
    }

    return { mine: outMine, theirs: outTheirs }
  }

  if (!quiet) conflicts.push(path)

  return quiet ? { mine, theirs: mine } : { mine, theirs }
}

interface MergeCopiesInput {
  base: WorkingCopy
  mine: WorkingCopy
  theirs: WorkingCopy
}

/** Merge the author's copy and the other save against the revision the author loaded. */
export function mergeCopies({ base, mine, theirs }: MergeCopiesInput): MergeResult {
  const conflicts: string[] = []
  const spec = merge({
    base: base.spec,
    mine: mine.spec,
    theirs: theirs.spec,
    path: "spec",
    conflicts,
    quiet: false,
  })
  const scenarios = merge({
    base: base.scenarios,
    mine: mine.scenarios,
    theirs: theirs.scenarios,
    path: "scenarios",
    conflicts,
    quiet: false,
  })
  const layout = merge({
    base: base.layout ?? undefined,
    mine: mine.layout ?? undefined,
    theirs: theirs.layout ?? undefined,
    path: "layout",
    conflicts: [],
    quiet: true,
  })
  // Each part merges only values of its own kind, so the guards keep every merged value.
  const copy = (side: "mine" | "theirs"): WorkingCopy => {
    const s = spec[side]
    const l = layout[side]
    const t = scenarios[side]

    return {
      spec: isObject(s) ? s : {},
      layout: isObject(l) ? l : null,
      scenarios: Array.isArray(t) ? t : [],
    }
  }

  return { conflicts, mine: copy("mine"), theirs: copy("theirs") }
}

const NODE_PATH = /^spec\.nodes\.([^.]+)(?:\.([^.[]+))?/
const RESPONSE_PATH = /^spec\.responses\.([^.]+)/
const SCENARIO_PATH = /^scenarios\[([^\]]+)\]/
const SECTION_PATH = /^spec\.([^.[]+)/

/** A node field in words: a changed `title` is the step's name; no field is "". */
function fieldWords(field: string | undefined): string {
  if (field === "title") return "name"

  return field ? humanize(field).toLowerCase() : ""
}

/**
 * A conflict path in words: `spec.nodes.tell_ticket.message` → "the step ‘Tell ticket’ (message)".
 * With `names` (node id → name, `entities/flow/model/node-names.ts`) the step is called
 * as its card is; a changed `title` reads as "(name)".
 */
export function describeConflict(path: string, names?: ReadonlyMap<string, string>): string {
  const node = NODE_PATH.exec(path)

  if (node) {
    const field = fieldWords(node[2])

    return `the step ‘${names?.get(defined(node[1], "node[1]")) ?? nodeName(defined(node[1], "node[1]"))}’${field ? ` (${field})` : ""}`
  }

  const response = RESPONSE_PATH.exec(path)

  if (response) return `the message ‘${humanize(defined(response[1], "response[1]"))}’`

  const scenario = SCENARIO_PATH.exec(path)

  if (scenario) return `the test ‘${scenario[1]}’`

  const section = SECTION_PATH.exec(path)

  if (section) return `the settings (${humanize(defined(section[1], "section[1]")).toLowerCase()})`

  return path
}
