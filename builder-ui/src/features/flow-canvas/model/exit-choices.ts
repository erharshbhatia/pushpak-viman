/**
 * The ways out a step offers when the author connects it: the exits its node type
 * takes (`entities/flow/model/handles.ts`: required, those in use, those its settings call for; all
 * of them with `all`), each in plain words with where it goes now. The same list the old canvas
 * showed as handles on a card, so connecting reaches every exit, folded failure exits included.
 * Pure.
 */

import type { BuilderCatalog } from "@/entities/flow"
import {
  configuredExits,
  friendlyOf,
  groupRank,
  exitText,
  orderExits,
  outgoingOf,
  handleCatalog,
  handlesFor,
  paletteTip,
  specNode,
} from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

/** One exit a step offers when connecting: in plain words, with where it goes now. */
export interface ExitChoice {
  label: string
  /** The exit in plain words ("Yes", "If the system fails"). */
  words: string
  /** Where it goes now (its first target), or null when it is free. */
  target: string | null
  required: boolean
}

interface ExitChoicesInput {
  spec: JsonObject
  stepId: string
  catalog: BuilderCatalog
  all?: boolean
}

/** The exits `stepId` offers to connect, in order; every exit its type takes when `all`. */
export function exitChoices({
  spec,
  stepId,
  catalog,
  all = false,
}: ExitChoicesInput): ExitChoice[] {
  const node = specNode(spec, stepId)
  const type = node?.type ?? ""
  const stored = node?.stored ?? {}
  const used = outgoingOf(spec, stepId)
  const handles = handlesFor({
    catalog: handleCatalog(catalog.nodeTypes, catalog.subgraphs),
    type,
    subgraphRef: node?.graph ?? undefined,
    usedLabels: used.map((g) => g.label),
    compact: !all,
    configured: configuredExits(stored),
  })
  const maxAttempts = typeof stored.max_attempts === "number" ? stored.max_attempts : undefined

  return orderExits(handles, { type, maxAttempts }).map((h) => ({
    label: h.label,
    words: exitText(h.label, { type, maxAttempts }),
    target: used.find((g) => g.label === h.label)?.targets[0]?.to ?? null,
    required: h.required,
  }))
}

interface HasExitsInput {
  spec: JsonObject
  stepId: string
  catalog: BuilderCatalog
}

/** Whether a step has any way out to connect (endings have none). */
export function hasExits({ spec, stepId, catalog }: HasExitsInput): boolean {
  return exitChoices({ spec, stepId, catalog, all: true }).length > 0
}

/** A kind of step to add, as the "add a step" list shows it. */
export interface TypeChoice {
  type: string
  title: string
  purpose: string
  /**
   * The palette's tooltip: the type, the purpose, and which exits it takes
   * (`entities/flow/model/palette.ts`).
   */
  tip: string
}

/** The kinds of step to add, by friendly group in palette order; preview types only when asked. */
export function typeGroups(catalog: BuilderCatalog, showPreview = false): [string, TypeChoice[]][] {
  const byGroup = new Map<string, TypeChoice[]>()

  for (const t of catalog.nodeTypes) {
    if (!t.runnable && !showPreview) continue

    if (!catalog.forms[t.type]) continue

    const f = friendlyOf(t.type)

    const choice = { type: t.type, title: f.title, purpose: f.purpose, tip: paletteTip(t) }
    const group = byGroup.get(f.group)

    if (group) group.push(choice)
    else byGroup.set(f.group, [choice])
  }

  return [...byGroup].toSorted(([a], [b]) => groupRank(a) - groupRank(b))
}
