/**
 * Problems the builder finds itself, added to the server's validation. Both are cases the engine's
 * linter accepts but a test chat then stops on:
 *
 * - **An extra button that goes nowhere** (`B101`). A question's extra buttons (`extra_options`,
 *   "Main menu") exit by `option.<id>`; the engine treats those exits as optional, so a button
 *   left "not handled" passes validation and the conversation stops when a customer taps it.
 * - **A detail nothing before the step fills** (`B102`). A message reads `ctx.<slot>` (a
 *   detail the author remembered) and no path from the start saves it before that step
 *   (`entities/flow/model/slot-flow.ts`, with the flows' outputs): the message cannot be written.
 *   Reads guarded by "when known" (`is defined`) are skipped, and so is a detail saved on some
 *   paths only.
 *
 * Each problem is a `Diagnostic` at the node, worded by `entities/flow/model/plain-errors.ts`; the
 * message carries the detail's name so the sentence never shows the slot. Pure and engine-generic.
 */

import {
  parseTemplate,
  type TemplatePart,
  NO_FLOW_FACTS,
  slotFlows,
  type FlowFacts,
  specContext,
  specNode,
  specResponse,
} from "@/entities/flow"
import { edgeTarget, specNodes } from "@/entities/flow"
import type { Diagnostic } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The code of an extra button that goes nowhere. */
export const UNWIRED_BUTTON = "B101"
/** The code of a detail read before any step saves it. */
export const UNFILLED_DETAIL = "B102"

/** Node fields that name a response (the engine's `response_refs`). */
const MESSAGE_FIELDS = [
  "message",
  "prompt",
  "summary",
  "customer_message",
  "choice_labels",
  "option_label",
] as const

interface ProblemInput {
  code: string
  path: string
  message: string
  hint: string
}

function problem({ code, path, message, hint }: ProblemInput): Diagnostic {
  return { code, severity: "error", message, yaml_path: path, hint }
}

/** A button's words in the base language (its response's text), or ''. */
function buttonText(spec: JsonObject, responseId: JsonValue | undefined): string {
  if (typeof responseId !== "string") return ""

  const [first] = texts(specResponse(spec, responseId).text)

  return (first ?? "").replace(/\{[{%][\s\S]*?[}%]\}/g, "").trim()
}

/** Extra buttons with no exit (`option.<id>` missing). */
export function unwiredButtons(spec: JsonObject): Diagnostic[] {
  const out: Diagnostic[] = []

  for (const { id: nodeId, stored: node } of specNodes(spec)) {
    if (node.type !== "CHOOSE" || !Array.isArray(node.extra_options)) continue

    const edges = asObject(node.edges)

    node.extra_options.forEach((option, index) => {
      const id = asObject(option).id

      if (typeof id !== "string" || id === "") return

      const label = buttonText(spec, asObject(option).label) || id
      const to = edgeTarget(edges[`option.${id}`])
      const wired = to?.form === "single" ? to.to !== "" : to !== null && to.entries.length > 0

      if (!wired) {
        out.push(
          problem({
            code: UNWIRED_BUTTON,
            path: `nodes.${nodeId}.extra_options.${index}`,
            message: `extra option '${id}' (${label}) of '${nodeId}' has no edge 'option.${id}'`,
            hint: "say where the button goes",
          }),
        )
      }
    })
  }

  return out
}

/** The response ids a node says (its message fields, retries, extra buttons), with their field. */
function messagesOf(node: JsonObject): { field: string; id: string }[] {
  const out: { field: string; id: string }[] = []

  for (const field of MESSAGE_FIELDS) {
    const id = node[field]

    if (typeof id === "string" && id !== "") out.push({ field, id })
  }

  for (const [key, id] of Object.entries(asObject(node.retry_prompts))) {
    if (typeof id === "string" && id !== "") out.push({ field: `retry_prompts.${key}`, id })
  }

  if (Array.isArray(node.extra_options)) {
    node.extra_options.forEach((o, i) => {
      const id = asObject(o).label

      if (typeof id === "string" && id !== "") out.push({ field: `extra_options.${i}.label`, id })
    })
  }

  return out
}

function texts(value: JsonValue | undefined, out: string[] = []): string[] {
  if (typeof value === "string") out.push(value)
  else if (value !== null && typeof value === "object" && !Array.isArray(value)) {
    for (const inner of Object.values(value)) texts(inner, out)
  }

  return out
}

/** The `ctx` slots a template reads unguarded (not inside a "when known" line). */
export function slotsRead(template: string): string[] {
  const out = new Set<string>()
  const visit = (parts: readonly TemplatePart[]) => {
    for (const part of parts) {
      const path = part.kind === "detail" || part.kind === "words" ? part.path : null
      const slot = path ? /^ctx\.([A-Za-z_]\w*)/.exec(path)?.[1] : undefined

      if (slot) out.add(slot)
    }
  }

  visit(parseTemplate(template))

  return [...out]
}

interface UnfilledDetailsInput {
  spec: JsonObject
  facts?: FlowFacts
  nameOf?: (slot: string) => string
}

/** Details read by a step's messages that no path from the start saves before the step. */
export function unfilledDetails({
  spec,
  facts = NO_FLOW_FACTS,
  nameOf = (slot) => slot,
}: UnfilledDetailsInput): Diagnostic[] {
  const declared = specContext(spec)
  const flows = slotFlows(spec, facts)
  const out: Diagnostic[] = []

  for (const [nodeId, flow] of flows) {
    const reported = new Set<string>()

    for (const { field, id } of messagesOf(specNode(spec, nodeId)?.stored ?? {})) {
      const response = specResponse(spec, id)

      for (const text of [...texts(response.text), ...texts(response.fallback)]) {
        for (const slot of slotsRead(text)) {
          if (reported.has(slot) || !(slot in declared) || flow.sometimes.has(slot)) continue

          reported.add(slot)
          out.push(
            problem({
              code: UNFILLED_DETAIL,
              path: `nodes.${nodeId}.${field}`,
              message: `ctx.${slot} (${nameOf(slot)}) is read by '${nodeId}' but no step before it saves it`,
              hint: "add a lookup before it",
            }),
          )
        }
      }
    }
  }

  return out
}

interface LocalProblemsInput {
  spec: JsonObject
  facts: FlowFacts | null
  nameOf?: (slot: string) => string
}

/** Every builder check over `spec` (the detail check only when the flows' outputs are known). */
export function localProblems({ spec, facts, nameOf }: LocalProblemsInput): Diagnostic[] {
  return [...unwiredButtons(spec), ...(facts ? unfilledDetails({ spec, facts, nameOf }) : [])]
}

interface UnfilledSlotsAtInput {
  spec: JsonObject
  nodeId: string
  facts?: FlowFacts
}

/** Which slots, among those a step's messages read, no path saves before it (for the panel). */
export function unfilledSlotsAt({
  spec,
  nodeId,
  facts = NO_FLOW_FACTS,
}: UnfilledSlotsAtInput): Set<string> {
  const found = new Set<string>()

  for (const d of unfilledDetails({ spec, facts })) {
    const match = /^ctx\.([A-Za-z_]\w*) .* is read by '([^']+)'/.exec(d.message)

    if (match && match[2] === nodeId) found.add(defined(match[1], "match[1]"))
  }

  return found
}
