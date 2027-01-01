/**
 * The outline view: a workflow read as an indented script, for a
 * reviewer who finds a big canvas (restart_instance has 68 steps) hard to follow.
 *
 *   When a customer says “I want to restart my instance” (or picks “Restart an instance” on the menu)
 *   1. Identify the customer's account
 *      - Not identified → Finish: not identified
 *   2. Look up: Read a count
 *   …
 *   How it ends
 *   ■ Finish: paid
 *
 * Rules:
 * - The main path reads top to bottom, numbered 1, 2, 3; a step's other ways out are indented
 *   under it in the card's business order and words (`entities/flow/model/step-exits.ts`); the
 *   steps a branch runs are numbered under their parent (2.1, 2.2, …).
 * - Each step is placed once. A way out to a step placed elsewhere reads "↺ back to step N"
 *   when that step leads back here (a loop), else "→ step N".
 * - Endings (finish and problem steps, and a step several steps share that only leads to
 *   endings, such as a hand-off) are listed once under "How it ends"; every way into one reads
 *   "→ <ending>".
 * - Steps the start never reaches are listed under "Not reached from the start".
 * - Names only (`entities/flow/model/node-names.ts`): never an id, a code or a `ctx` path.
 *
 * Pure and deterministic: the same document gives the same outline.
 */

import {
  menuLabelOf,
  nodeNamesOf,
  nodesOf,
  stepExits,
  storyOfNode,
  type StepExit,
  NO_VOCABULARY,
  ownTitle,
  storyDoc,
  type Story,
  type StoryNode,
  type StoryVocabulary,
  pathWords,
  specHeader,
  entryOf,
} from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject } from "@/shared/lib/json"

/**
 * A piece of a line: plain words, the step the line places, or a reference to a step placed
 * elsewhere.
 */
export type OutlinePart =
  | { kind: "text"; text: string }
  | { kind: "step"; nodeId: string; text: string }
  | { kind: "ref"; nodeId: string; text: string }

/** What a line of the outline is: a way in, a heading, a stage, a step, a way out or an ending. */
export type OutlineRole = "trigger" | "heading" | "stage" | "step" | "branch" | "ending"

/** One line of the outline: its role, indent, number, the card it opens and its words. */
export interface OutlineLine {
  role: OutlineRole
  /** Indent level (0 for the main path). */
  depth: number
  /** A step's number ("3", "2.1"); null for other lines. */
  number: string | null
  /** The card this line opens. */
  nodeId: string | null
  parts: OutlinePart[]
  /** A way out of the step above, shown as a "- " item. */
  bullet: boolean
}

/** A workflow read as an indented script, with each placed step's number. */
export interface Outline {
  title: string
  lines: OutlineLine[]
  /** Node id → its step number, for the steps that have one. */
  numbers: ReadonlyMap<string, string>
}

const TALK_PREFIX = {
  COLLECT: "Ask",
  CONFIRM: "Ask",
  CHOOSE: "Ask",
  INFORM: "Tell",
  RESPOND: "Reply",
} satisfies Record<string, string>
const ENDING_TYPES = new Set(["COMPLETE", "FAIL"])

interface EmitChainInput {
  chain: readonly string[]
  depth: number
  lead?: string
}

interface RefToInput {
  target: string
  from: string
}

interface ChainFromInput {
  start: string
  parent: string | null
}

export function outlineOf(spec: JsonObject, vocabulary: StoryVocabulary = NO_VOCABULARY): Outline {
  const nodes = nodesOf(spec)
  const ids = [...nodes.keys()]
  const known = new Set(ids)
  const doc = storyDoc(spec, vocabulary)
  const storyNodes: StoryNode[] = [...nodes.values()].map(({ id, type, stored }) => ({
    id,
    type,
    config: stored,
  }))
  const names = nodeNamesOf({ nodes: storyNodes, doc, vocabulary })
  const nameOf = (id: string) => names.get(id) ?? "a step"
  const stories = new Map<string, Story>(
    ids.map((id) => [
      id,
      storyOfNode({ node: defined(nodes.get(id), "nodes.get(id)"), doc, vocabulary }),
    ]),
  )
  const exits = new Map<string, StepExit[]>(
    ids.map((id) => [
      id,
      stepExits({
        node: defined(nodes.get(id), "nodes.get(id)"),
        story: defined(stories.get(id), "stories.get(id)"),
        doc,
        known,
      }),
    ]),
  )
  const entryId = entryOf(spec)
  const entry = entryId !== null && known.has(entryId) ? entryId : null

  const sources = new Map<string, Set<string>>()

  for (const [id, out] of exits) {
    for (const e of out) {
      if (e.target === id) continue

      const set = sources.get(e.target) ?? new Set<string>()

      set.add(id)
      sources.set(e.target, set)
    }
  }

  const isEnding = (id: string) => ENDING_TYPES.has(nodes.get(id)?.type ?? "UNKNOWN")
  const endingLike = new Map<string, boolean>()
  const isSharedEnd = (id: string): boolean => {
    const hit = endingLike.get(id)

    if (hit !== undefined) return hit

    const out = exits.get(id) ?? []
    const shared =
      isEnding(id) ||
      (id !== entry &&
        (sources.get(id)?.size ?? 0) >= 2 &&
        out.length > 0 &&
        out.every((e) => isEnding(e.target)))

    endingLike.set(id, shared)

    return shared
  }

  const reachCache = new Map<string, Set<string>>()
  const reachable = (from: string): Set<string> => {
    const hit = reachCache.get(from)

    if (hit) return hit

    const seen = new Set<string>()
    const queue = [from]

    while (queue.length) {
      const id = defined(queue.shift(), "queue.shift()")

      for (const e of exits.get(id) ?? []) {
        if (seen.has(e.target)) continue

        seen.add(e.target)
        queue.push(e.target)
      }
    }

    reachCache.set(from, seen)

    return seen
  }

  const lines: OutlineLine[] = []
  const placed = new Map<string, string>()
  const counters = new Map<string, number>()
  const endings: string[] = []
  const emitted = new Set<string>()
  const noteEnding = (id: string) => {
    if (!endings.includes(id)) endings.push(id)
  }

  const stepPart = (id: string): OutlinePart => ({ kind: "step", nodeId: id, text: stepText(id) })
  const refTo = ({ target, from }: RefToInput): OutlinePart => {
    if (isSharedEnd(target)) {
      noteEnding(target)

      return { kind: "ref", nodeId: target, text: `→ ${nameOf(target)}` }
    }

    const number = placed.get(target) ?? "?"
    // Back, when the step is already above and leads round to here; else onward.
    const loop = emitted.has(target) && (target === from || reachable(target).has(from))

    return {
      kind: "ref",
      nodeId: target,
      text: loop
        ? `↺ back to step ${number} (${nameOf(target)})`
        : `→ step ${number} (${nameOf(target)})`,
    }
  }

  function stepText(id: string): string {
    const { type, stored: node } = defined(nodes.get(id), "nodes.get(id)")
    const story = defined(stories.get(id), "stories.get(id)")
    const name = nameOf(id)
    const own = ownTitle(node)
    const prefix = lookup(TALK_PREFIX, type)
    let text: string

    if (prefix && story.message) text = `${own ?? prefix}: “${story.message}”`
    else if (story.message) text = `${name}: “${story.message}”`
    else text = shortStep({ type, name })

    if (story.buttons.length) text += ` ${story.buttons.map((b) => `[${b}]`).join(" ")}`
    else if (type === "CHOOSE" && typeof node.options === "string" && node.options.trim())
      text += ` [a choice from: ${pathWords(node.options)}]`

    return text
  }

  /** Reserve the run of steps from `start` (its first new way out each time), numbering them. */
  function chainFrom({ start, parent }: ChainFromInput): string[] {
    const chain: string[] = []
    const key = parent ?? ""
    let current: string | undefined = start

    while (current !== undefined && !placed.has(current) && !isSharedEnd(current)) {
      const count = (counters.get(key) ?? 0) + 1

      counters.set(key, count)
      placed.set(current, parent ? `${parent}.${count}` : String(count))
      chain.push(current)
      current = (exits.get(current) ?? []).find(
        (e) => !placed.has(e.target) && !isSharedEnd(e.target),
      )?.target
    }

    return chain
  }

  /**
   * Print a reserved run of steps. `lead` is the way in from the step above ("If none"): a run
   * of one step reads on one line ("- If none → 8.1. Tell: … → Finish"), a longer run under a
   * line of its own ("- If none:").
   */
  function emitChain({ chain, depth, lead }: EmitChainInput): void {
    let at = depth
    let leadIn: OutlinePart[] = []

    if (lead !== undefined && chain.length > 1) {
      lines.push(
        outlineLine({
          role: "branch",
          depth,
          number: null,
          nodeId: defined(chain[0], "chain[0]"),
          parts: [{ kind: "text", text: `${lead}:` }],
          bullet: true,
        }),
      )
      at = depth + 1
    } else if (lead !== undefined) {
      leadIn = [{ kind: "text", text: `${lead} → ` }]
    }

    chain.forEach((id, i) => {
      const out = exits.get(id) ?? []
      const next = chain[i + 1]
      const onward = next === undefined ? -1 : out.findIndex((e) => e.target === next)
      const number = defined(placed.get(id), "placed.get(id)")
      const parts: OutlinePart[] = [...(i === 0 ? leadIn : []), stepPart(id)]
      // One way out, to a step placed elsewhere: it closes the line ("Tell … → Finish").
      const only = out.length === 1 && onward === -1 ? defined(out[0], "out[0]") : null
      const closes = only !== null && (placed.has(only.target) || isSharedEnd(only.target))

      emitted.add(id)

      if (closes) parts.push({ kind: "text", text: " " }, refTo({ target: only.target, from: id }))

      lines.push(
        outlineLine({
          role: "step",
          depth: at,
          number,
          nodeId: id,
          parts,
          bullet: i === 0 && leadIn.length > 0,
        }),
      )

      if (closes) return

      out.forEach((e, k) => {
        if (k === onward) {
          if (out.length > 1) {
            const go: OutlinePart = {
              kind: "ref",
              nodeId: defined(next, "next"),
              text: `→ go on to step ${placed.get(defined(next, "next"))}`,
            }

            lines.push(
              outlineLine({
                role: "branch",
                depth: at + 1,
                number: null,
                nodeId: id,
                parts: [{ kind: "text", text: `${e.words} ` }, go],
                bullet: true,
              }),
            )
          }
        } else if (placed.has(e.target) || isSharedEnd(e.target)) {
          lines.push(
            outlineLine({
              role: "branch",
              depth: at + 1,
              number: null,
              nodeId: id,
              parts: [{ kind: "text", text: `${e.words} ` }, refTo({ target: e.target, from: id })],
              bullet: true,
            }),
          )
        } else {
          emitChain({
            chain: chainFrom({ start: e.target, parent: number }),
            depth: at + 1,
            lead: e.words,
          })
        }
      })
    })
  }

  for (const line of triggerLines(spec, entry)) lines.push(line)

  if (entry) emitChain({ chain: chainFrom({ start: entry, parent: null }), depth: 0 })

  const unreached = ids.filter((id) => !placed.has(id) && !isSharedEnd(id))

  if (unreached.length) {
    const start = lines.length

    for (const id of unreached)
      if (!placed.has(id)) emitChain({ chain: chainFrom({ start: id, parent: null }), depth: 1 })

    lines.splice(start, 0, heading("Not reached from the start"))
  }

  // Endings no way leads to are still listed once, after the ones the script names.
  for (const id of ids) if (isSharedEnd(id)) noteEnding(id)

  if (endings.length) {
    lines.push(heading("How it ends"))

    // An ending's own ways out may name further endings: the list grows while it is read.
    for (let i = 0; i < endings.length; i++) {
      const id = defined(endings[i], "endings[i]")
      const out = exits.get(id) ?? []
      const parts: OutlinePart[] = [{ kind: "text", text: "■ " }, stepPart(id)]

      if (out.length === 1)
        parts.push(
          { kind: "text", text: " " },
          refTo({ target: defined(out[0], "out[0]").target, from: id }),
        )

      lines.push(outlineLine({ role: "ending", depth: 0, number: null, nodeId: id, parts }))

      if (out.length === 1) continue

      for (const e of out) {
        lines.push(
          outlineLine({
            role: "branch",
            depth: 1,
            number: null,
            nodeId: id,
            parts: [{ kind: "text", text: `${e.words} ` }, refTo({ target: e.target, from: id })],
            bullet: true,
          }),
        )
      }
    }
  }

  const named = specHeader(spec).title
  const title = named?.trim() ? named : "This workflow"

  return { title, lines, numbers: placed }
}

interface ShortStepInput {
  type: string
  name: string
}

/**
 * A step by its name, a lookup or an action said as one ("Look up: Get health", "Do: Create
 * order").
 */
export function shortStep({ type, name }: ShortStepInput): string {
  if (type === "FETCH" && !/^look up/i.test(name)) return `Look up: ${name}`

  if (type === "ACT" && !/^do\b/i.test(name)) return `Do: ${name}`

  return name
}

interface OutlineLineInput {
  role: OutlineRole
  depth: number
  number: string | null
  nodeId: string | null
  parts: OutlinePart[]
  bullet?: boolean
}

function outlineLine({
  role,
  depth,
  number,
  nodeId,
  parts,
  bullet = false,
}: OutlineLineInput): OutlineLine {
  return { role, depth, number, nodeId, parts, bullet }
}

function heading(text: string): OutlineLine {
  return outlineLine({
    role: "heading",
    depth: 0,
    number: null,
    nodeId: null,
    parts: [{ kind: "text", text }],
  })
}

/** "When a customer says “…” or “…” (or picks “…” on the menu)", one line per way in. */
function triggerLines(spec: JsonObject, entry: string | null): OutlineLine[] {
  const trigger = (text: string): OutlineLine =>
    outlineLine({
      role: "trigger",
      depth: 0,
      number: null,
      nodeId: entry,
      parts: [{ kind: "text", text }],
    })

  if (specHeader(spec).kind === "SUBGRAPH") return [trigger("When another workflow runs this one")]

  const intents = Array.isArray(spec.intents) ? spec.intents.map(asObject) : []
  const out: OutlineLine[] = []

  for (const intent of intents) {
    const examples = asObject(intent.examples)
    const phrases = examples.en ?? Object.values(examples)[0]
    const said = Array.isArray(phrases)
      ? phrases.filter((p): p is string => typeof p === "string").slice(0, 2)
      : []
    const menu = menuLabelOf(intent)
    const says = said.length ? `says ${said.map((p) => `“${p}”`).join(" or ")}` : ""
    const picks = menu ? `picks “${menu}” on the menu` : ""

    if (!says && !picks) continue

    out.push(trigger(`When a customer ${says && picks ? `${says} (or ${picks})` : says || picks}`))
  }

  return out.length ? out : [trigger("When the workflow starts")]
}

/** One line as text, indented three spaces a level. */
export function lineText(line: OutlineLine): string {
  const indent = "   ".repeat(line.depth)
  const bullet = line.bullet ? "- " : ""

  return `${indent}${bullet}${line.parts.map((p) => partText(line, p)).join("")}`
}

/** A part as text: the step a line places carries its number ("7.1. Set selected instance"). */
export function partText(line: OutlineLine, part: OutlinePart): string {
  return part.kind === "step" && line.number ? `${line.number}. ${part.text}` : part.text
}

/** The outline as plain text ("Copy as text"), with the workflow's title on top. */
export function outlineText(outline: Outline): string {
  return [outline.title, "", ...outline.lines.map(lineText)].join("\n")
}

/** A stage as the outline groups by it: its name and its steps (node ids). */
export interface OutlineStage {
  id: string
  title: string
  nodes: readonly string[]
}

/**
 * The outline grouped by stage: a heading before the main-path steps of each stage
 * ("Stage 2 · Check and choose an instance"), the numbering kept. A branch stays under the step it
 * leaves from, and a stage whose steps are all in branches is headed where it is first entered; the lists after the main path ("Not reached from the start", "How it ends") are
 * not grouped. A flow with fewer than two stages is left as it is.
 */
export function groupByStage(outline: Outline, stages: readonly OutlineStage[]): Outline {
  const flow = stages.filter((s) => s.nodes.length > 0)

  if (flow.length < 2) return outline

  const stageOf = new Map<string, { stage: OutlineStage; index: number }>()

  flow.forEach((stage, index) => stage.nodes.forEach((id) => stageOf.set(id, { stage, index })))
  const lines: OutlineLine[] = []
  const named = new Set<string>()
  let current: string | null = null
  let grouping = true

  for (const l of outline.lines) {
    if (l.role === "heading") grouping = false

    if (grouping && l.role === "step" && l.nodeId) {
      const at = stageOf.get(l.nodeId)
      // Inside a branch only a stage not named yet is headed: its steps may all be in branches.
      const opens = at && (l.depth === 0 ? at.stage.id !== current : !named.has(at.stage.id))

      if (at && opens) {
        if (l.depth === 0) current = at.stage.id

        named.add(at.stage.id)
        lines.push(
          outlineLine({
            role: "stage",
            depth: l.depth,
            number: null,
            nodeId: null,
            parts: [{ kind: "text", text: `Stage ${at.index + 1} · ${at.stage.title}` }],
          }),
        )
      }
    }

    lines.push(l)
  }

  return { ...outline, lines }
}
