import {
  nodeFields,
  outEdges,
  pretty,
  specNodeNames,
  nodesOf,
  stepExits,
  storyOfNode,
  storyDoc,
  type StoryVocabulary,
  type NodeSpec,
} from "@/entities/flow"
/**
 * The version page's step read-out as plain data: the same sections, in the same order, as the
 * draft's side column (header, summary, settings, what happens next, reached from, more options).
 * Words come from the catalog and the story helpers the editors use; ids, formulas and the stored
 * node are kept apart as `technical` so the panel can fold them away. Pure.
 */
import { describe, kindLabel, type Setting } from "@/features/flow-canvas"
import { asObject, type JsonObject } from "@/shared/lib/json"

export interface ReadOutLink {
  /** The step the link opens (the app shows its name, never this). */
  stepId: string
  stepName: string
  words: string
}

export interface StepReadOut {
  kind: string
  name: string
  summary: string
  notes: string[]
  settings: Setting[]
  next: ReadOutLink[]
  reachedFrom: ReadOutLink[]
  /** The reusable flow this step runs, by its plain title, with where to open it. */
  reusableFlow: { title: string; graphId: string; version: number } | null
  technical: { id: string; type: string; exits: string[]; stored: string }
}

/** Settings that state a formula or type code, not words: they stay under the technical details. */
const TECHNICAL_LABELS = new Set(["Accepts only", "Expects"])

/** Drop those settings and the chips that only repeat an id the same row already names in words. */
function plainSettings(settings: Setting[], codes: ReadonlySet<string>): Setting[] {
  return settings.flatMap((s) => {
    if (TECHNICAL_LABELS.has(s.label)) return []

    if (!s.chips) return [s]

    const chips = s.chips.filter((c) => !codes.has(c))
    const { chips: _dropped, ...rest } = s
    const kept: Setting = rest

    if (chips.length > 0) kept.chips = chips

    return [kept]
  })
}

interface StepReadOutInput {
  spec: JsonObject
  stepId: string
  vocabulary: StoryVocabulary
}

/** The read-out of step `stepId`, or null when the version has no such step. */
export function stepReadOut({ spec, stepId, vocabulary }: StepReadOutInput): StepReadOut | null {
  const nodes = nodesOf(spec)
  const node = nodes.get(stepId)

  if (!node) return null

  const names = specNodeNames(spec, vocabulary)
  const nameOf = (id: string) => names.get(id) ?? id
  const doc = storyDoc(spec, vocabulary)
  const known = new Set(nodes.keys())
  const exitsOf = (n: NodeSpec) =>
    stepExits({ node: n, story: storyOfNode({ node: n, doc, vocabulary }), doc, known })
  const described = describe({ node, spec, vocabulary })
  const { type, stored } = node

  const next = exitsOf(node).map((e) => ({
    stepId: e.target,
    stepName: nameOf(e.target),
    words: e.words,
  }))
  const reachedFrom: ReadOutLink[] = []

  for (const [id, other] of nodes) {
    for (const e of exitsOf(other)) {
      if (e.target === stepId)
        reachedFrom.push({ stepId: id, stepName: nameOf(id), words: e.words })
    }
  }

  const codes = new Set<string>()

  for (const key of ["tool", "graph", "source", "policy"] as const) {
    const value = stored[key]

    if (typeof value === "string") codes.add(value)
  }

  for (const call of Object.values(asObject(stored.calls))) {
    const tool = asObject(call).tool

    if (typeof tool === "string") codes.add(tool)
  }

  const ref = type === "SUBGRAPH" && node.graph !== null ? /^(.+)@(\d+)$/.exec(node.graph) : null
  const reusableFlow = ref
    ? {
        title: vocabulary.subgraphs.get(`${ref[1]}@${ref[2]}`) ?? (ref[1] ?? "").replace(/_/g, " "),
        graphId: ref[1] ?? "",
        version: Number(ref[2]),
      }
    : null

  return {
    kind: kindLabel(type),
    name: nameOf(stepId),
    summary: described.sentence,
    notes: described.notes,
    settings: plainSettings(described.settings, codes),
    next,
    reachedFrom,
    reusableFlow,
    technical: {
      id: stepId,
      type,
      exits: outEdges(stored).map(
        (e) => `${e.label}${e.when !== null ? ` when ${e.when}` : ""} → ${e.to}`,
      ),
      stored: pretty(nodeFields(stored)),
    },
  }
}
