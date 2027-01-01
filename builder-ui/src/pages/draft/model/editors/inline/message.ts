/**
 * A message as the author edits it: the text in one language
 * of a response, read and written in place. The response record is created on the first
 * keystroke and named after the node (`newResponseId`), never shown. A fixed-wording response
 * keeps its words in `text`, an AI-phrased one in `fallback`; only the `default` channel is
 * edited here (other channels are kept). Clearing a translation removes it, so that language
 * falls back to English again (graph-format §8). Pure.
 */

import { chipLabel, parseTemplate, specNodes, specResponse, specResponses } from "@/entities/flow"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { newResponse } from "./model"

const CHANNEL = "default"

/** The language every message is written in first. */
export const BASE_LANGUAGE = "en"

function sectionOf(response: JsonObject): "text" | "fallback" {
  return response.mode === "LLM_PHRASED" ? "fallback" : "text"
}

interface MessageTextInput {
  spec: JsonObject
  responseId: string
  language?: string
}

/** The response's text in `language` (default channel), or ''. */
export function messageText({
  spec,
  responseId,
  language = BASE_LANGUAGE,
}: MessageTextInput): string {
  const response = specResponse(spec, responseId)
  const value = asObject(asObject(response[sectionOf(response)])[language])[CHANNEL]

  return typeof value === "string" ? value : ""
}

export function messageLanguages(spec: JsonObject, responseId: string): string[] {
  const response = specResponse(spec, responseId)

  return Object.keys(asObject(response[sectionOf(response)]))
}

export function hasResponse(spec: JsonObject, responseId: string): boolean {
  return responseId !== "" && responseId in specResponses(spec)
}

interface WithMessageTextInput {
  spec: JsonObject
  responseId: string
  language: string
  text: string
}

/** The document with the response's `language` text set (the response created when missing). */
export function withMessageText({
  spec,
  responseId,
  language,
  text,
}: WithMessageTextInput): JsonObject {
  const responses = specResponses(spec)
  const response = responseId in responses ? asObject(responses[responseId]) : newResponse()
  const section = sectionOf(response)
  const byLanguage: JsonObject = { ...asObject(response[section]) }

  if (text === "" && language !== BASE_LANGUAGE) {
    const channels: JsonObject = { ...asObject(byLanguage[language]) }

    delete channels[CHANNEL]

    if (Object.keys(channels).length === 0) delete byLanguage[language]
    else byLanguage[language] = channels
  } else {
    byLanguage[language] = { ...asObject(byLanguage[language]), [CHANNEL]: text }
  }

  return {
    ...spec,
    responses: { ...responses, [responseId]: { ...response, [section]: byLanguage } },
  }
}

const REF_FIELDS = [
  "message",
  "prompt",
  "summary",
  "customer_message",
  "choice_labels",
  "option_label",
]

interface OtherUsersInput {
  spec: JsonObject
  responseId: string
  nodeId: string
}

/** Nodes other than `nodeId` that use response `responseId` (the panel says it is shared). */
export function otherUsers({ spec, responseId, nodeId }: OtherUsersInput): string[] {
  const out: string[] = []

  for (const { id, stored: node } of specNodes(spec)) {
    if (id === nodeId) continue

    const refs: JsonValue[] = [
      ...REF_FIELDS.map((f) => node[f] ?? null),
      ...Object.values(asObject(node.retry_prompts)),
      ...(Array.isArray(node.extra_options)
        ? node.extra_options.map((o) => asObject(o).label ?? null)
        : []),
    ]

    if (refs.includes(responseId)) out.push(id)
  }

  return out
}

interface MessagePreviewInput {
  spec: JsonObject
  responseId: string
  chars?: number
}

/**
 * A one-line preview of a response's text, for the "reuse an existing message" list: details
 * read as their names (`‹Account ID›`), never as template code.
 */
export function messagePreview({ spec, responseId, chars = 60 }: MessagePreviewInput): string {
  // Details read as their names, never as template code; an empty message is not named by its id.
  const text = readableText(spec, messageText({ spec, responseId })).replace(/\s+/g, " ").trim()

  if (text === "") return "An empty message"

  return text.length > chars ? `${text.slice(0, chars - 1)}…` : text
}

/** A template as plain words, each detail as `‹its name›`. */
export function readableText(spec: JsonObject, template: string): string {
  return parseTemplate(template)
    .map((part) => (part.kind === "text" ? part.text : `‹${chipLabel({ part, spec, types: [] })}›`))
    .join("")
}
