/**
 * Marks the canvas draws over nodes and edges: diff results (added, removed, changed)
 * and validation findings (error, warning). Produced by pure code (diff, diagnostics), drawn
 * by the flow canvas (`features/flow-canvas`).
 */

import { nodeIdOfPath } from "./document"
import type { RunView } from "./run"

/** Why a node or edge is marked: a change, or a finding. */
export type HighlightKind = "added" | "removed" | "changed" | "error" | "warning"

/** A node's mark, with what its tooltip says. */
export interface NodeHighlight {
  kind: HighlightKind
  /** Shown as the node's tooltip (diagnostic messages, changed fields, ...). */
  messages?: string[]
  /** Validation findings on this node, things to fix and suggestions apart. */
  findings?: FindingTally
}

/** How many errors and warnings a node has. */
interface FindingTally {
  errors: number
  warnings: number
}

/** Every mark on the canvas: nodes, edges, and a diagnosis route. */
export interface CanvasHighlight {
  diagnosisRoute?: { planned: ReadonlySet<string>; taken: ReadonlySet<string> }
  nodes: ReadonlyMap<string, NodeHighlight>
  /** Edge id (`<source>--<label>--<index>`) → mark. */
  edges?: ReadonlyMap<string, HighlightKind>
  /** Findings about the workflow as a whole (on no card), so the canvas counts them too. */
  workflow?: FindingTally
  /**
   * A path being shown: its cards and edges are lit, every other card and edge is
   * dimmed. Node ids are canvas ids; edge ids as in `edges`. It wins over `emphasis`.
   */
  path?: CanvasEmphasis
  /** A test chat's run on the shown path: its steps carry what they did and their values. */
  run?: RunView
  /**
   * A part to show: when set, the canvas draws these nodes and edges as usual,
   * emphasised, and dims everything else. A shown `path` takes its place.
   */
  emphasis?: CanvasEmphasis
}

/** The nodes and edges shown at full strength (the rest dimmed). */
interface CanvasEmphasis {
  nodes: ReadonlySet<string>
  edges: ReadonlySet<string>
}

interface WithPathInput {
  highlight: CanvasHighlight
  path: CanvasEmphasis | null
  run?: RunView | null
}

/** `highlight` with a path shown on it (unchanged for null). */
export function withPath({ highlight, path, run = null }: WithPathInput): CanvasHighlight {
  if (path === null) return highlight

  return run === null ? { ...highlight, path } : { ...highlight, path, run }
}

export const NO_HIGHLIGHT: CanvasHighlight = { nodes: new Map() }

interface DiagnosticLike {
  code: string
  severity: "error" | "warning"
  message: string
  yaml_path: string
}

/**
 * Validation findings → node marks: a node with any error is `error`, else `warning`. Each
 * finding becomes one message (the card's problem count and the problems drawer list them);
 * `describe` words it, plainly on the draft canvas, else "code: message".
 */
export function diagnosticsHighlight<D extends DiagnosticLike>(
  diagnostics: readonly D[],
  describe: (d: D) => string = (d) => `${d.code}: ${d.message}`,
): CanvasHighlight {
  const nodes = new Map<string, NodeHighlight>()
  const workflow: FindingTally = { errors: 0, warnings: 0 }
  const tally = (t: FindingTally, d: D): FindingTally =>
    d.severity === "error" ? { ...t, errors: t.errors + 1 } : { ...t, warnings: t.warnings + 1 }

  for (const d of diagnostics) {
    const id = nodeIdOfPath(d.yaml_path)

    if (!id) {
      Object.assign(workflow, tally(workflow, d))
      continue
    }

    const seen = nodes.get(id)
    const kind = seen?.kind === "error" || d.severity === "error" ? "error" : "warning"
    const findings = tally(seen?.findings ?? { errors: 0, warnings: 0 }, d)

    nodes.set(id, { kind, messages: [...(seen?.messages ?? []), describe(d)], findings })
  }

  return { nodes, workflow }
}

/**
 * Every validation finding the highlight holds, on cards and about the workflow as a whole:
 * the same numbers the validation verdict shows.
 */
export function highlightTally(highlight: CanvasHighlight): FindingTally {
  let errors = highlight.workflow?.errors ?? 0
  let warnings = highlight.workflow?.warnings ?? 0

  for (const mark of highlight.nodes.values()) {
    errors += mark.findings?.errors ?? 0
    warnings += mark.findings?.warnings ?? 0
  }

  return { errors, warnings }
}

/** The canvas badge in the verdict's words: "3 to fix · 1 suggestion" (empty for none). */
export function tallyWords({ errors, warnings }: FindingTally): string {
  const parts: string[] = []

  if (errors > 0) parts.push(`${errors} to fix`)

  if (warnings > 0) parts.push(`${warnings} suggestion${warnings === 1 ? "" : "s"}`)

  return parts.join(" · ")
}
