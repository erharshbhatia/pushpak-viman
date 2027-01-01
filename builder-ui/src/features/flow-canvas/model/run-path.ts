/**
 * A test's path through its workflow, for "Show a path" (merged with the old
 * "Show a run"). A test that names the steps it expects (`expect.cursor`,
 * `assert.visited`) uses the builder's own reader (`path.ts`). A test that only scripts what the
 * customer says (buttons, events, time passing) is walked here: a small, read-only walk that
 * answers each question with the next scripted message and follows the success-like way out of
 * everything else. It is an approximation, and the step strip says so. Pure; engine-generic.
 */
import {
  pathFromCoverage,
  pathFromScenario,
  type EdgeLookup,
  type PathStep,
  isFailureExit,
  nodesOf,
  type StepExit,
  entryOf,
} from "@/entities/flow"
import { edgeTarget } from "@/entities/flow"
import { fixtureBase, typedText } from "@/entities/scenario"
import type { CoveragePath } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

const text = (v: JsonValue | undefined): string => (typeof v === "string" ? v : "")

function namesSteps(scenario: JsonValue): boolean {
  const o = asObject(scenario)
  const visited = asObject(o.assert).visited

  if (Array.isArray(visited) && visited.length) return true

  return (Array.isArray(o.script) ? o.script : []).some(
    (item) => text(asObject(asObject(item).expect).cursor) !== "",
  )
}

type Item =
  | { kind: "user"; button: string | null; text: string }
  | { kind: "event"; status: string }
  | { kind: "advance" }
  | { kind: "new" }

function itemsOf(scenario: JsonValue): Item[] {
  const out: Item[] = []

  const script = asObject(scenario).script

  for (const raw of Array.isArray(script) ? script : []) {
    const item = asObject(raw)

    if (item.user !== undefined) {
      const u = item.user
      const said = typedText(u)

      out.push(
        said !== null
          ? { kind: "user", button: null, text: said }
          : { kind: "user", button: text(asObject(u).button) || null, text: "" },
      )
    } else if (item.event !== undefined)
      out.push({ kind: "event", status: text(asObject(item.event).status) })
    else if (item.advance !== undefined) out.push({ kind: "advance" })
    else if (item.contact !== undefined && asObject(item.contact).new === true)
      out.push({ kind: "new" })
  }

  return out
}

interface WalkScriptInput {
  spec: JsonObject
  scenario: JsonValue
  exits: ReadonlyMap<string, StepExit[]>
}

function walkScript({ spec, scenario, exits }: WalkScriptInput): PathStep[] {
  const nodes = nodesOf(spec)
  const entry = entryOf(spec) ?? ""

  if (!nodes.has(entry)) return []

  const items = itemsOf(scenario)
  const fixture = (fixtureBase(asObject(scenario).fixture) ?? "").toUpperCase()
  let i = 0

  // The first message opens the conversation; it is not an answer.
  if (items[0]?.kind === "user" && items[0].button === null) i = 1

  let lastStatus = ""
  const steps: PathStep[] = [{ nodeId: entry, via: [] }]
  const take = (pred: (it: Item) => boolean): Item | null => {
    while (i < items.length) {
      const it = defined(items[i++], "items[i++]")

      if (pred(it)) return it
    }

    return null
  }
  let at = entry

  for (let guard = 0; guard < 400; guard++) {
    const node = defined(nodes.get(at), "nodes.get(at)")
    const { type } = node
    const out = exits.get(at) ?? []

    if (["COMPLETE", "FAIL", "HANDOFF"].includes(type) || out.length === 0) break

    const by = (label: string) => out.find((e) => e.label === label)
    const firstOrdinary = out.find((e) => !isFailureExit({ type, label: e.label }))
    let next: StepExit | undefined

    if (type === "CHOOSE") {
      const it = take((x) => x.kind === "user" && x.button !== null)

      if (!it || it.kind !== "user") break

      next = by(`choice.${it.button}`) ?? by(`option.${it.button}`) ?? by("next") ?? firstOrdinary
    } else if (type === "CONFIRM") {
      const it = take((x) => x.kind === "user")

      if (!it || it.kind !== "user") break

      next = by(it.button === "no" || /^no\b/i.test(it.text) ? "no" : "yes")
    } else if (type === "COLLECT") {
      const it = take((x) => x.kind === "user" || x.kind === "advance")

      if (!it) break

      next = it.kind === "advance" ? (by("timeout") ?? by("exhausted")) : by("next")
    } else if (type === "WAIT_EVENT" || type === "WAIT_TIMER") {
      if (type === "WAIT_TIMER") next = by("next")
      else {
        const it = i < items.length ? defined(items[i++], "items[i++]") : null

        if (!it) break

        if (it.kind === "event") {
          lastStatus = it.status
          next = by("next")
        } else if (it.kind === "user") next = by("turn") ?? by("next")
        else next = by("timeout")
      }
    } else if (type === "BRANCH") {
      next = (lastStatus ? by(lastStatus) : undefined) ?? by("default")
      const list = edgeTarget(node.edges.next)

      if (!next && list?.form === "list") {
        // A guarded list: its "otherwise" entry (we cannot read the data).
        const k = list.entries.findIndex((item) => item.when === null)

        next = out.find(
          (e) => e.label === "next" && e.index === (k >= 0 ? k : list.entries.length - 1),
        )
      }

      next = next ?? firstOrdinary
    } else if (type === "FETCH") {
      // A refusal the test's fixture is named after ("so_duplicate_order" → DUPLICATE_ORDER).
      next =
        out.find(
          (e) => e.label.startsWith("business_error.") && fixture.includes(e.label.slice(15)),
        ) ?? by("next")
    } else if (type === "ACT") {
      next = by("confirmed") ?? by("next")
    } else if (type === "SUBGRAPH") {
      // A reused flow answers its own questions: it takes the customer's messages up to the next
      // event.
      while (i < items.length && defined(items[i], "items[i]").kind === "user") i++

      next = firstOrdinary
    } else {
      next = by("next") ?? firstOrdinary
    }

    if (!next) break

    steps.push({ nodeId: next.target, via: [next.edgeId] })
    at = next.target
  }

  return steps
}

/** A test's path through its workflow, and whether it was walked from the script. */
export interface ScenarioPath {
  steps: PathStep[]
  /** The test names no step: the path is walked from its script (an approximation). */
  approximate: boolean
}

/** A computed coverage path as a test's path. */
export function coveragePath(path: CoveragePath, exits: EdgeLookup): ScenarioPath {
  return { steps: pathFromCoverage(path, exits), approximate: false }
}

interface ScenarioPathInput {
  spec: JsonObject
  scenario: JsonValue
  exits: ReadonlyMap<string, StepExit[]>
}

/** The path `scenario` takes through `spec` (see the module note). */
export function scenarioPath({ spec, scenario, exits }: ScenarioPathInput): ScenarioPath {
  if (namesSteps(scenario))
    return { steps: pathFromScenario({ spec, scenario, exits }), approximate: false }

  return { steps: walkScript({ spec, scenario, exits }), approximate: true }
}
