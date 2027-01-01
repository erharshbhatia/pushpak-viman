import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

/**
 * Validation findings as one set:
 *
 * - `anchorFindings`: a finding about a message or a rules table that one card uses moves to
 *   that card's field, so it is grouped under the card, marks the card and shows on its field
 *   ("This message reads a detail…" under "The workflow as a whole").
 * - `findingCounts`: one count of things to fix and suggestions, used by the verdict, every
 *   group heading and the canvas badge, so the numbers always agree.
 * - `structureOnly`: whether the engine stopped at the draft's structure (it could not read
 *   the draft as a workflow, so the deeper checks did not run yet).
 *
 * Pure: no React.
 */
import { exitText } from "./exit-plan"
import { skippedSave } from "./slot-flow"
import { hasNode, specNode, specNodes } from "./spec"

interface Located {
  yaml_path: string
  code?: string
  message?: string
}

/** The way into a step that skips saving a value it reads: where to fix it, for a plain sentence. */
interface SkippedSave {
  /** The step that reads the value. */
  reader: string
  /** `ctx.<slot>`. */
  value: string
  /** The step whose way out leaves without saving it, and that way out in words. */
  node: string
  exit: string
}

/**
 * "ctx.X is read by N but is not written on every path" (V006): the finding moves to the exit that
 * skips saving X (so "open" lands there) and carries what the sentence needs to say how to fix it.
 */
function skippedSaveFinding(
  d: Located,
  spec: JsonObject,
): { yaml_path: string; skip: SkippedSave } | null {
  const m = /ctx\.([A-Za-z0-9_]+) is read by (.+) but is not written on every path/.exec(
    d.message ?? "",
  )

  if (d.code !== "V006" || !m) return null

  const reader =
    /^nodes\.([^.[\]]+)/.exec(d.yaml_path)?.[1] ??
    /'([^']+)'/.exec(defined(m[2], "m[2]"))?.[1] ??
    ""

  if (!hasNode(spec, reader)) return null

  const gap = skippedSave({ spec, reader, slot: defined(m[1], "m[1]") })

  if (!gap) return null

  const exit = exitText(gap.label, { type: specNode(spec, gap.node)?.type ?? "" })

  return {
    yaml_path: `nodes.${gap.node}.edges.${gap.label}`,
    skip: { reader, value: `ctx.${defined(m[1], "m[1]")}`, node: gap.node, exit },
  }
}

/** Keys of a node that never name a message (its exits, name and notes). */
const NOT_MESSAGES = new Set([
  "type",
  "title",
  "description",
  "edges",
  "guard",
  "timeout",
  "tool",
  "policy",
])

/** Where a card refers to response `id`: `nodes.<node>.<key>` (or `…<key>[i]`), else null. */
function messageUse(spec: JsonObject, id: string): string | null {
  for (const { id: nodeId, stored } of specNodes(spec)) {
    for (const [key, value] of Object.entries(stored)) {
      if (NOT_MESSAGES.has(key)) continue

      if (value === id) return `nodes.${nodeId}.${key}`

      if (Array.isArray(value)) {
        const index = value.indexOf(id)

        if (index >= 0) return `nodes.${nodeId}.${key}[${index}]`
      }
    }
  }

  return null
}

/** Where a card uses rules table `id`: `nodes.<node>.policy`, else null. */
function policyUse(spec: JsonObject, id: string): string | null {
  for (const { id: nodeId, stored } of specNodes(spec)) {
    if (stored.policy === id) return `nodes.${nodeId}.policy`
  }

  return null
}

/**
 * The findings with those about a message (`responses.<id>…`, `prompts.<id>`) or a rules table
 * (`policies.<id>…`) moved to the card that uses it, and a value read before every path saved
 * it (V006) moved to the exit that skips saving it, with `skip` set. Findings nothing uses keep
 * their place.
 */
export function anchorFindings<D extends Located>(
  diagnostics: readonly D[],
  spec: JsonObject,
): D[] {
  return diagnostics.map((d) => {
    const skipped = skippedSaveFinding(d, spec)

    if (skipped) return { ...d, ...skipped }

    const match = /^(responses|prompts|policies)\.([^.[\]]+)/.exec(d.yaml_path)

    if (!match) return d

    const use =
      match[1] === "policies"
        ? policyUse(spec, defined(match[2], "match[2]"))
        : messageUse(spec, defined(match[2], "match[2]"))

    return use ? { ...d, yaml_path: use } : d
  })
}

/** How many errors and warnings a list of findings has. */
interface FindingCounts {
  errors: number
  warnings: number
}

/** Counts the errors and warnings among `diagnostics`. */
export function findingCounts(
  diagnostics: readonly { severity?: "error" | "warning" }[],
): FindingCounts {
  let errors = 0
  let warnings = 0

  for (const d of diagnostics) {
    if (d.severity === "warning") warnings++
    else errors++
  }

  return { errors, warnings }
}

interface PluralInput {
  n: number
  one: string
  many: string
}

const plural = ({ n, one, many }: PluralInput) => `${n} ${n === 1 ? one : many}`

/** "2 things to fix · 1 suggestion", "1 suggestion", "nothing to fix": one wording everywhere. */
export function countWords({ errors, warnings }: FindingCounts): string {
  const parts: string[] = []

  if (errors > 0) parts.push(plural({ n: errors, one: "thing to fix", many: "things to fix" }))

  if (warnings > 0) parts.push(plural({ n: warnings, one: "suggestion", many: "suggestions" }))

  return parts.length ? parts.join(" · ") : "nothing to fix"
}

/**
 * Whether the engine stopped at the draft's structure: every finding is a structure error
 * (V001), which is what the engine reports when it cannot read the draft as a workflow. The
 * deeper checks (paths, messages, actions) run once these are fixed.
 */
export function structureOnly(
  diagnostics: readonly { code: string; severity?: string }[],
): boolean {
  return (
    diagnostics.length > 0 &&
    diagnostics.every((d) => d.code === "V001" && d.severity !== "warning")
  )
}
