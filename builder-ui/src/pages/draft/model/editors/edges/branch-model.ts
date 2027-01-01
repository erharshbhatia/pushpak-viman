/**
 * The BRANCH node's routing as the editor shows it (graph-format §6.4 BRANCH): either
 * by conditions — the guarded `next` list read as "if / else if / otherwise" — or by the value
 * of one field (`switch`), whose edge labels are the values plus `default`. The common exits
 * (`skip`, `error`, `timeout`, `unknown`) are never cases; they are listed apart. Switching
 * modes removes the other mode's routes, and the editor asks first (never a silent
 * conversion). Pure: no React.
 */
import {
  cleared,
  textOf,
  addLabel,
  isElse,
  removeLabel,
  type OutgoingLabel,
  type OutgoingTarget,
} from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { isArray, isObject, isString } from "@/shared/lib/guards"
import { parseJson, type JsonObject } from "@/shared/lib/json"

/** How a BRANCH routes: by if/otherwise conditions, or by a field's value. */
export type BranchMode = "conditions" | "value"

/** The edge label conditions mode routes through. */
export const NEXT = "next"
/** The edge label value mode takes when no case matches. */
export const DEFAULT_CASE = "default"

/** The exits any node may have, apart from its routes. */
export const OTHER_EXITS = ["skip", "error", "timeout", "unknown"] as const
export type OtherExit = (typeof OTHER_EXITS)[number]

const OTHER_EXIT_LABELS: readonly string[] = OTHER_EXITS

/** Whether a label is one of a BRANCH's other exits (skip, error, timeout, unknown). */
export function isOtherExit(label: string): label is OtherExit {
  return OTHER_EXIT_LABELS.includes(label)
}

/** The mode the stored config says: value mode when it has a switch. */
export function branchModeOf(config: JsonObject): BranchMode {
  return textOf(config.switch).trim() !== "" ? "value" : "conditions"
}

// --- conditions mode -------------------------------------------------------------------

/** One "if … go to …" row: its condition text, target, and the stored entry's other keys. */
export interface ConditionRoute {
  when: string
  to: string
  /** The stored list entry (kept so its other keys and a stored form survive). */
  entry?: OutgoingTarget
}

/** A BRANCH's `next` read as if/otherwise rows, or why it can't be. */
export interface ConditionRoutes {
  routes: ConditionRoute[]
  /** The else target ('' when there is none yet). */
  otherwise: string
  /**
   * Why the stored `next` can't be read as if/otherwise (an else branch not last, more than one
   * else): the editor then shows the list as stored, unchanged.
   */
  irregular: string | null
}

/** `next` read as if / else if / otherwise. A plain `next: X` is "otherwise go to X". */
export function readConditionRoutes(labels: readonly OutgoingLabel[]): ConditionRoutes {
  const next = labels.find((g) => g.label === NEXT)

  if (!next) return { routes: [], otherwise: "", irregular: null }

  if (next.form === "single")
    return { routes: [], otherwise: next.targets[0]?.to ?? "", irregular: null }

  const elses = next.targets.filter(isElse)
  const last = next.targets.at(-1)

  if (elses.length > 1 || (elses.length === 1 && last && !isElse(last)))
    return { routes: [], otherwise: "", irregular: "the otherwise branch is not the last one" }

  const routes = next.targets.flatMap((t) =>
    isElse(t) ? [] : [{ when: textOf(t.when), to: t.to, entry: t }],
  )

  return { routes, otherwise: elses[0]?.to ?? "", irregular: null }
}

interface WriteConditionRoutesInput {
  labels: readonly OutgoingLabel[]
  routes: readonly ConditionRoute[]
  otherwise: string
}

/**
 * `labels` with `next` written from the rows: rows without a target are not stored yet (an
 * edge needs a target); with no condition rows `next` is a plain edge to the otherwise target.
 * Other labels keep their place.
 */
export function writeConditionRoutes({
  labels,
  routes,
  otherwise,
}: WriteConditionRoutesInput): OutgoingLabel[] {
  const stored = routes.filter((r) => r.to !== "")
  const before = labels.find((g) => g.label === NEXT)
  const storedElse = before?.form === "list" ? before.targets.find(isElse) : undefined
  let group: OutgoingLabel | null = null

  if (stored.length > 0) {
    const targets: OutgoingTarget[] = stored.map((r) =>
      Object.assign({}, r.entry, {
        to: r.to,
        // An unchanged condition keeps its stored form (a boolean literal stays a boolean).
        when: r.entry && textOf(r.entry.when) === r.when ? r.entry.when : r.when,
      }),
    )

    // The stored else entry keeps its form (`when: null`) and other keys.
    if (otherwise !== "")
      targets.push(storedElse ? { ...storedElse, to: otherwise } : { to: otherwise })

    group = { label: NEXT, form: "list", targets }
  } else if (otherwise !== "" && storedElse) {
    // The last condition removed: the stored else entry keeps its form and keys.
    group = { label: NEXT, form: "list", targets: [{ ...storedElse, to: otherwise }] }
  } else if (otherwise !== "") {
    group = { label: NEXT, form: "single", targets: [{ to: otherwise }] }
  }

  const at = labels.findIndex((g) => g.label === NEXT)

  if (!group) return labels.filter((g) => g.label !== NEXT)

  if (at < 0) return [group, ...labels]

  return labels.map((g, i) => (i === at ? group : g))
}

// --- value mode --------------------------------------------------------------------------

/** The case labels of a switch: everything but `default`, `next` and the other exits. */
export function caseLabels(labels: readonly OutgoingLabel[]): OutgoingLabel[] {
  return labels.filter((g) => g.label !== DEFAULT_CASE && g.label !== NEXT && !isOtherExit(g.label))
}

/** The target of a single-target label, or ''. */
export function targetOf(labels: readonly OutgoingLabel[], label: string): string {
  return labels.find((g) => g.label === label)?.targets[0]?.to ?? ""
}

interface RouteLabelInput {
  labels: OutgoingLabel[]
  label: string
  to: string
}

/** Route `label` to `to` (a new plain edge, or the first target of an existing one); '' removes it. */
export function routeLabel({ labels, label, to }: RouteLabelInput): OutgoingLabel[] {
  if (to === "") return removeLabel(labels, label)

  if (!labels.some((g) => g.label === label)) return addLabel({ labels, label, to })

  return labels.map((g) =>
    g.label === label
      ? { ...g, targets: g.targets.map((t, i) => (i === 0 ? { ...t, to } : t)) }
      : g,
  )
}

interface RouteRemainingInput {
  labels: OutgoingLabel[]
  values: readonly string[]
  to: string
}

/** Give every value without a case a case to `to` ("+ all remaining values"). */
export function routeRemaining({ labels, values, to }: RouteRemainingInput): OutgoingLabel[] {
  let out = labels

  for (const value of values)
    if (!out.some((g) => g.label === value)) out = addLabel({ labels: out, label: value, to })

  return out
}

const RESERVED = new Set([DEFAULT_CASE, NEXT, ...OTHER_EXITS])

interface CaseValueProblemInput {
  text: string
  kind: "text" | "whole number"
  taken: readonly string[]
  fixed?: readonly string[] | null
}

/**
 * Why `text` can't be a case value here, or null when it can. One rule for adding and renaming:
 * a value the field can take, written as an edge label, not used twice.
 */
export function caseValueProblem({
  text,
  kind,
  taken,
  fixed = null,
}: CaseValueProblemInput): string | null {
  const value = text.trim()

  if (value === "") return "enter a value"

  if (RESERVED.has(value)) return `“${value}” is the name of another exit; it can't be a value`

  if (fixed && !fixed.includes(value)) return `“${value}” is not one of ${fixed.join(", ")}`

  if (kind === "whole number" && !/^\d+$/.test(value))
    return "this field holds numbers: use a whole number (0 or more)"

  if (kind === "text" && !/^[A-Za-z0-9_]+$/.test(value))
    return "a value is letters, digits and _ only (no spaces or quotes)"

  if (taken.includes(value)) return `“${value}” already has a route`

  return null
}

interface CaseMismatchInput {
  value: string
  fixed: readonly string[] | null
  field: string
}

/** Why a stored case can never match the field's values (shown inline; the server misses it). */
export function caseMismatch({ value, fixed, field }: CaseMismatchInput): string | null {
  if (!fixed || fixed.includes(value)) return null

  return `can never match: ${field} is one of ${fixed.join(", ")}`
}

interface RenameCaseInput {
  labels: OutgoingLabel[]
  from: string
  to: string
}

/** Rename a case (the caller checks `caseValueProblem` first). */
export function renameCase({ labels, from, to }: RenameCaseInput): OutgoingLabel[] {
  return labels.map((g) => (g.label === from ? { ...g, label: to } : g))
}

interface ModeSwitchLossInput {
  mode: BranchMode
  labels: readonly OutgoingLabel[]
  switchText?: string
}

// --- switching modes ---------------------------------------------------------------------

/** What switching away from `mode` would remove, in words, or null when nothing would be lost. */
export function modeSwitchLoss({
  mode,
  labels,
  switchText = "",
}: ModeSwitchLossInput): string | null {
  if (mode === "conditions") {
    const { routes, otherwise, irregular } = readConditionRoutes(labels)
    const next = labels.find((g) => g.label === NEXT)

    if (!next) return null

    if (irregular) return `the ${next.targets.length} stored branches of next will be removed`

    const n = routes.length
    const parts: string[] = []

    if (n > 0) parts.push(`${n} condition${n === 1 ? "" : "s"}`)

    if (otherwise !== "") parts.push("the otherwise route")

    return parts.length > 0 ? `${parts.join(" and ")} will be removed` : null
  }

  const cases = caseLabels(labels).length
  const parts: string[] = []

  if (switchText.trim() !== "") parts.push(`the field (${switchText.trim()})`)

  if (cases > 0) parts.push(`${cases} case${cases === 1 ? "" : "s"}`)

  if (labels.some((g) => g.label === DEFAULT_CASE)) parts.push("the “anything else” route")

  if (labels.some((g) => g.label === NEXT)) parts.push("next")

  return parts.length > 0 ? `${parts.join(" and ")} will be removed` : null
}

/** Conditions → value: drop `next` (the switch is set when a field is picked). */
export function toValueMode(labels: readonly OutgoingLabel[]): OutgoingLabel[] {
  return labels.filter((g) => g.label !== NEXT)
}

/** Value → conditions: drop the cases and `default`, and unset `switch`. */
export function toConditionsMode(
  config: JsonObject,
  labels: readonly OutgoingLabel[],
): { config: JsonObject; labels: OutgoingLabel[] } {
  const next: JsonObject = { ...config }
  const unset = cleared(config.switch)

  if (unset === undefined) delete next.switch
  else next.switch = unset

  return { config: next, labels: labels.filter((g) => isOtherExit(g.label)) }
}

// --- covered values -------------------------------------------------------------

/** Whether every one of `values` has its own route. */
export function coversAll(labels: readonly OutgoingLabel[], values: readonly string[]): boolean {
  return values.length > 0 && values.every((v) => targetOf(labels, v) !== "")
}

/**
 * "Anything else" is not the author's to pick when every value has its own route: the engine still
 * wants a `default`, so it is set to the last value's step (it can't be taken). An author's own
 * default is kept.
 */
export function withCoveredDefault(
  labels: OutgoingLabel[],
  values: readonly string[],
): OutgoingLabel[] {
  if (!coversAll(labels, values) || targetOf(labels, DEFAULT_CASE) !== "") return labels

  return addLabel({
    labels,
    label: DEFAULT_CASE,
    to: targetOf(labels, defined(values[values.length - 1], "values[values.length - 1]")),
  })
}

// --- unfinished conditions --------------------------------------------------------

/** A condition the author wrote but has not given a step yet (an edge needs a target). */
export interface DraftRoute {
  when: string
}

const DRAFT_KEY = "builder.branchDrafts"
const drafts = new Map<string, DraftRoute[]>()

/** The browser's storage (none outside a browser). */
function storage(): Storage | null {
  return typeof window === "undefined" ? null : window.localStorage
}

function readStore(): Record<string, DraftRoute[]> {
  try {
    const raw = storage()?.getItem(DRAFT_KEY)

    if (!raw) return {}

    return parseDraftStore(raw)
  } catch {
    return {}
  }
}

/**
 * The stored unfinished conditions, by `graph/node`, from DRAFT_KEY's text. Storage is outside
 * input: a key whose value is not a list is dropped, and so is a route without a text `when`.
 * Throws when the text is not JSON.
 */
export function parseDraftStore(raw: string): Record<string, DraftRoute[]> {
  const stored = parseJson(raw)

  if (!isObject(stored)) return {}

  const store: Record<string, DraftRoute[]> = {}

  for (const [key, routes] of Object.entries(stored)) {
    if (!isArray(routes)) continue

    store[key] = routes.flatMap((route) =>
      isObject(route) && isString(route.when) ? [{ when: route.when }] : [],
    )
  }

  return store
}

interface DraftRoutesInput {
  graphId: string
  nodeId: string
}

/**
 * Unfinished conditions of a BRANCH: never dropped. They can't be stored in the
 * graph (an edge needs a target), so they are kept for the author in this browser, by graph
 * and node, until they get a step or are removed.
 */
export function draftRoutes({ graphId, nodeId }: DraftRoutesInput): DraftRoute[] {
  const key = `${graphId}/${nodeId}`

  return drafts.get(key) ?? readStore()[key] ?? []
}

interface KeepDraftRoutesInput {
  graphId: string
  nodeId: string
  routes: readonly DraftRoute[]
}

/** Keeps a BRANCH's unfinished conditions for this browser, dropping blank ones. */
export function keepDraftRoutes({ graphId, nodeId, routes }: KeepDraftRoutesInput): void {
  const key = `${graphId}/${nodeId}`
  const kept = routes.filter((r) => r.when.trim() !== "")

  drafts.set(key, kept)

  try {
    const store = readStore()

    if (kept.length > 0) store[key] = kept
    else delete store[key]

    storage()?.setItem(DRAFT_KEY, JSON.stringify(store))
  } catch {
    // Storage may be unavailable (private mode): the in-memory copy still lasts the session.
  }
}

/** Labels a mode does not use (shown with a remove button, never silently dropped). */
export function strayLabels(mode: BranchMode, labels: readonly OutgoingLabel[]): string[] {
  if (mode === "conditions")
    return labels.flatMap((g) => (g.label !== NEXT && !isOtherExit(g.label) ? [g.label] : []))

  return labels.some((g) => g.label === NEXT) ? [NEXT] : []
}
