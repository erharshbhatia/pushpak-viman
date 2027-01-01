/**
 * A template → a full graph document for a new graph id and kind: the header, then
 * for a ROOT graph one intent and the pending-question defaults, for a SUBGRAPH an interface
 * whose outcomes are the template's COMPLETE outcomes. Mirrors the engine's draft skeleton
 * (`application/builder/drafts.py::skeleton`). Pure.
 */
import { humanizeId as humanize, intentIdFromName, hasNode, specNodes } from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

import type { GraphTemplate } from "../config/templates"

/** A published ready-made flow, as the catalog lists it (`/catalog/subgraphs`). */
export interface PublishedPart {
  ref: string
  graph_id: string
  version: number
  title: string
  outputs: readonly { name: string; type: string }[]
  outcomes: readonly string[]
}

/** The outcome a flow that identifies the customer ends with when it found them. */
const IDENTIFIED = "IDENTIFIED"

/**
 * The published flow that identifies the customer (latest version), or null: one that can end
 * as found (`IDENTIFIED`) or whose title says it identifies. It finds the customer from the
 * mobile they write from, as a ready-made flow does, so the author's workflow never asks for a
 * reference first.
 */
export function identifyPart(parts: readonly PublishedPart[]): PublishedPart | null {
  const fits = parts.filter(
    (p) => p.outcomes.includes(IDENTIFIED) || /^identif/i.test(p.title.trim()),
  )
  const latest = new Map<string, PublishedPart>()

  for (const part of fits) {
    const seen = latest.get(part.graph_id)

    if (!seen || part.version > seen.version) latest.set(part.graph_id, part)
  }

  return [...latest.values()].toSorted((a, b) => a.graph_id.localeCompare(b.graph_id))[0] ?? null
}

interface WithReadyMadePartsInput {
  body: JsonObject
  template: Pick<GraphTemplate, "usesParts">
  parts: readonly PublishedPart[]
}

/**
 * The template's body with its own cards replaced by the ready-made flows it uses, where the
 * server has one: `identify` turns "Identify the customer" (typed reference) and "Remember who
 * the customer is" into one step that runs the identify flow, saves what it gives back
 * (`save_as: ctx`, one slot per output) and goes on when the customer is found; any other
 * ending says so politely and finishes. Without such a flow the body is unchanged.
 */
export function withReadyMadeParts({ body, template, parts }: WithReadyMadePartsInput): JsonObject {
  if (!template.usesParts?.includes("identify")) return body

  const part = identifyPart(parts)

  if (!part || !hasNode(body, "identify_customer")) return body

  const found = part.outcomes.includes(IDENTIFIED) ? IDENTIFIED : part.outcomes[0]

  if (!found) return body

  const edges: JsonObject = {}

  for (const outcome of part.outcomes)
    edges[outcome] = outcome === found ? "ask_problem" : "reply_not_found"

  const { remember_customer: _remember, ...rest } = asObject(body.nodes)
  const context: JsonObject = { ...asObject(body.context) }

  delete context.reference
  delete context.link

  for (const output of part.outputs) {
    if (!(output.name in context)) context[output.name] = { type: output.type, source: "COMPUTED" }
  }

  const types = { ...asObject(body.types) }

  delete types.LinkResult
  const responses: JsonObject = { ...asObject(body.responses) }

  delete responses.identify_customer
  responses.reply_not_found = {
    mode: "TEMPLATE",
    text: {
      en: {
        default:
          "Sorry, we could not find your account. Please contact us with your customer details.",
      },
    },
  }

  return {
    ...body,
    types,
    context,
    nodes: {
      ...rest,
      identify_customer: {
        type: "SUBGRAPH",
        title: "Identify the customer",
        graph: part.ref,
        input: {},
        save_as: "ctx",
        edges,
      },
      reply_not_found: {
        type: "RESPOND",
        title: "Say we could not find the account",
        message: "reply_not_found",
        edges: { next: "done" },
      },
    },
    responses,
  }
}

/** The kind of graph a template becomes: a root workflow or a reusable part. */
export type TemplateKind = "ROOT" | "SUBGRAPH"

interface BuildFromTemplateInput {
  template: GraphTemplate
  graphId: string
  kind: TemplateKind
  about?: { name?: string; description?: string; phrases?: readonly string[] }
  intentId?: string
  parts?: readonly PublishedPart[]
}

/**
 * The template as a new graph. The author's name is the title and names the one way to start
 * (no title, intent or example made from the generated id); without a name
 * the id reads as words. The way to start has only the phrases the author gave.
 */
export function buildFromTemplate({
  template,
  graphId,
  kind,
  about = {},
  intentId,
  parts = [],
}: BuildFromTemplateInput): JsonObject {
  const title = about.name?.trim() || humanize(graphId)
  const body = withReadyMadeParts({ body: structuredClone(template.body), template, parts })
  const graph: JsonObject = {
    id: graphId,
    version: 1,
    kind,
    title,
    description: about.description?.trim() || template.description,
  }

  if (kind === "SUBGRAPH") {
    return { graph, interface: { inputs: {}, outputs: {}, outcomes: outcomesOf(body) }, ...body }
  }

  return {
    graph,
    // Only the author's phrases: the name is not what customers say.
    intents: [
      {
        id: intentId ?? intentIdFromName(title, []),
        description: title,
        examples: { en: [...(about.phrases ?? [])] },
        buttons: [],
      },
    ],
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    ...body,
  }
}

/** The distinct outcomes of the document's COMPLETE nodes, in node order. */
export function outcomesOf(document: JsonObject): string[] {
  const out: string[] = []

  for (const { type, outcome } of specNodes(document)) {
    if (type === "COMPLETE" && outcome !== null && !out.includes(outcome)) out.push(outcome)
  }

  return out
}
