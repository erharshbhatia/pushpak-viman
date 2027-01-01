/**
 * The open draft as a working copy, in pure functions: what was last loaded or saved
 * (`server`), what the author has now (`working`), whether they differ (dirty), and which
 * diagnostics belong to which node and field. The React side (pages/draft/model/session.ts)
 * holds one of these and talks to the API.
 */
import { nodeIdOfPath } from "@/entities/flow"
import { canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The parts of a draft the author edits: document, layout and tests. */
export interface WorkingCopy {
  spec: JsonObject
  layout: JsonObject | null
  scenarios: JsonValue[]
}

interface ApplyPatchInput {
  working: WorkingCopy
  loaded: { spec: JsonObject; scenarios: JsonValue[] }
  patch: { spec?: JsonObject; scenarios?: JsonValue[] }
}

/**
 * A tab's save (Settings, Scenarios: `{spec?, scenarios?}` computed from the copy it loaded)
 * applied to the shared working copy: only the top-level spec keys the tab changed against
 * what it loaded (added, changed or removed) are taken, so edits other tabs hold in the
 * working copy (the canvas's nodes and layout) survive.
 */
export function applyPatch({ working, loaded, patch }: ApplyPatchInput): WorkingCopy {
  let spec = working.spec

  if (patch.spec) {
    const next: JsonObject = { ...spec }

    for (const key of new Set([...Object.keys(loaded.spec), ...Object.keys(patch.spec)])) {
      const was = loaded.spec[key]
      const now = patch.spec[key]

      if (canonical(was) === canonical(now)) continue

      if (now === undefined) delete next[key]
      else next[key] = now
    }

    spec = next
  }

  return { ...working, spec, scenarios: patch.scenarios ?? working.scenarios }
}

/** Positions are saved with the draft but are not content: moving a node is still an edit. */
export function isDirty(server: WorkingCopy, working: WorkingCopy): boolean {
  return canonical(server) !== canonical(working)
}

interface DiagnosticLike {
  code: string
  severity: "error" | "warning"
  message: string
  yaml_path: string
  hint?: string | null
}

/** Diagnostics of one node, keyed by the path inside it (`guard`, `edges.next[0].when`, ``). */
export function nodeDiagnostics<D extends DiagnosticLike>(
  diagnostics: readonly D[],
  nodeId: string,
): Map<string, D[]> {
  const out = new Map<string, D[]>()
  const prefix = `nodes.${nodeId}`

  for (const d of diagnostics) {
    if (nodeIdOfPath(d.yaml_path) !== nodeId) continue

    const rest = d.yaml_path.slice(prefix.length).replace(/^\./, "")

    out.set(rest, [...(out.get(rest) ?? []), d])
  }

  return out
}

/** The diagnostics at `fieldPath` (as `nodeDiagnostics` keys it) or below it. */
export function diagnosticsUnder<D>(byPath: ReadonlyMap<string, D[]>, fieldPath: string): D[] {
  const out: D[] = []

  for (const [path, list] of byPath) {
    if (path === fieldPath || path.startsWith(`${fieldPath}.`) || path.startsWith(`${fieldPath}[`))
      out.push(...list)
  }

  return out
}

/** "a.b[0].c" for a field path (as the API formats yaml_path). */
export function formatPath(path: readonly (string | number)[]): string {
  let text = ""

  for (const part of path) text += pathPart(text, part)

  return text
}

/** One part of a field path, written after the path so far. */
function pathPart(text: string, part: string | number): string {
  if (typeof part === "number") return `[${part}]`

  return text ? `.${part}` : part
}

/** How many errors and warnings a list of findings has. */
export interface Counts {
  errors: number
  warnings: number
}

export function countBySeverity(diagnostics: readonly { severity: "error" | "warning" }[]): Counts {
  let errors = 0
  let warnings = 0

  for (const d of diagnostics) {
    if (d.severity === "error") errors++
    else warnings++
  }

  return { errors, warnings }
}
