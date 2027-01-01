import { type JsonObject } from "@/shared/lib/json"

/**
 * The ways out of one step as the path and outline views read them: every wired edge
 * of a stored node, in the card's business order (`orderExits`), each in the card's words — a
 * plain exit by `exitText`, a guarded entry by its condition ("If Accounts › Count is 1",
 * "Otherwise"), the "run only if" exit turned around (`skipText`). Unwired exits are left out:
 * a reader follows what the workflow does, not what it could do. Pure; engine-generic.
 */
import { edgeId } from "./document"
import { exitText, orderExits, type ExitContext } from "./exit-plan"
import { specNodes, type NodeSpec } from "./spec"
import {
  conditionText,
  skipText,
  storyOf,
  type Story,
  type StoryDoc,
  type StoryVocabulary,
} from "./story"

/** One wired way out of a step. */
export interface StepExit {
  /** The edge label (the handle), for ordering only; never shown. */
  label: string
  /** Position inside a guarded list (0 for a plain edge). */
  index: number
  /** The canvas edge id (`<source>--<label>--<index>`). */
  edgeId: string
  /** The node it goes to. */
  target: string
  /** The exit in plain words ("Not found", "If time runs out", "If … is “Paid”"). */
  words: string
}

/** Only these are failures: the step could not do its job. */
const FAILURES = new Set(["error", "unknown", "failed"])

interface IsFailureExitInput {
  type: string
  label: string
}

/**
 * Whether an exit is a real failure: the flow canvas folds these into a red badge, and a test's
 * script is walked past them (`features/flow-canvas/model/run-path.ts`). Skipped, timed out, no
 * reply, out of tries and not-picked-up-in-time are ordinary branches of the flow, never failures.
 */
export function isFailureExit({ label }: IsFailureExitInput): boolean {
  return FAILURES.has(label)
}

/** The nodes of a document, read, by id. */
export function nodesOf(spec: JsonObject): Map<string, NodeSpec> {
  return new Map(specNodes(spec).map((node) => [node.id, node]))
}

interface StoryOfNodeInput {
  node: NodeSpec
  doc: StoryDoc
  vocabulary: StoryVocabulary
}

/** The story of a stored node (its kind, message, buttons and exit words). */
export function storyOfNode({ node, doc, vocabulary }: StoryOfNodeInput): Story {
  return storyOf({ node: { id: node.id, type: node.type, config: node.stored }, doc, vocabulary })
}

interface StepExitsInput {
  node: NodeSpec
  story: Story
  doc: StoryDoc
  known: ReadonlySet<string>
}

/** Every wired exit of node `id`, in business order, worded. Targets not in the document are dropped. */
export function stepExits({ node, story, doc, known }: StepExitsInput): StepExit[] {
  const { id } = node
  const out: StepExit[] = []

  for (const { label, target } of node.exits) {
    if (target.form === "single") {
      const raw = target.to

      if (!known.has(raw)) continue

      const words =
        label === "skip"
          ? (skipText(node.stored.guard, doc.fields) ?? exitText(label, story.exits))
          : null

      out.push({
        label,
        index: 0,
        edgeId: edgeId({ source: id, edgeLabel: label, index: 0 }),
        target: raw,
        words: words ?? exitText(label, story.exits),
      })
    } else {
      target.entries.forEach(({ to, when }, index) => {
        if (!known.has(to)) return

        const prefix = label === "next" ? "" : `${exitText(label, story.exits)}: `

        out.push({
          label,
          index,
          edgeId: edgeId({ source: id, edgeLabel: label, index }),
          target: to,
          words: `${prefix}${conditionText(when, doc.fields)}`,
        })
      })
    }
  }

  return orderExits(out, story.exits)
}

/** One way out as a picker lists it. */
export interface ExitOption {
  label: string
  words: string
}

interface ExitOptionsInput {
  labels: readonly string[]
  words: (label: string) => string
  ctx: ExitContext
}

/** The exit labels as picker options: the one vocabulary (`words`) in the one business order. */
export function exitOptions({ labels, words, ctx }: ExitOptionsInput): ExitOption[] {
  return orderExits(
    labels.map((label) => ({ label, words: words(label) })),
    ctx,
  )
}
