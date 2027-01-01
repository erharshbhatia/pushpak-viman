/**
 * Answers the author types on a CHOOSE: each answer is
 * a label ("No power"); its value is generated from the label once (`no_power`) and never
 * shown. The engine keeps `choices` as the values and renders each button through the
 * `choice_labels` response with `item` = the value, so the labels live in one generated
 * template per language:
 *
 *   {% if item == 'no_power' %}No power{% elif item == 'voltage' %}Voltage problem{% else %}{{ item }}{% endif %}
 *
 * which this module writes and reads back. A `choice_labels` template it did not write is
 * kept until the author edits the answers. Each answer routes by its own exit,
 * `choice.<value>`, so a label with spaces never reaches an edge label; answers
 * without their own exit take `next` ("any other answer"). Engine-generic. Pure.
 */
import {
  readLabelMap,
  readLabelsTemplate,
  answerExits,
  CHOICE_PREFIX,
  slugOf,
  uniqueId,
  specResponse,
  specResponses,
} from "@/entities/flow"
import type { OutgoingLabel } from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { machineId } from "../inline/model"

/** One typed answer of a question: its value and its English label. */
export interface Answer {
  /** The generated value (`choices[i]`), never shown. */
  id: string
  /** The label in English (the default language). */
  label: string
}

/** A question's typed answers, their labels per language, and where they came from. */
export interface Answers {
  answers: Answer[]
  /** Labels by language other than the default: language → id → label. */
  translations: Record<string, Record<string, string>>
  /** Whether the labels come from a template this module wrote (or there is none yet). */
  generated: boolean
}

/** Re-exported: the one reader of a CHOOSE's label template lives in `entities/flow/model/answer-labels.ts`. */
export { readLabelsTemplate }

/** The language answer labels are written in first. */
export const DEFAULT_LANGUAGE = "en"
const CHANNEL = "default"

/** Characters a label can't hold inside the generated template, replaced by plain ones. */
export function cleanLabel(label: string): string {
  return label.replace(/[{}]/g, (c) => (c === "{" ? "(" : ")")).replace(/%/g, " percent")
}

/** The generated template for `labels` (id → label), or null when there are no answers. */
export function labelsTemplate(
  ids: readonly string[],
  labels: Readonly<Record<string, string>>,
): string | null {
  if (ids.length === 0) return null

  const branches = ids.map(
    (id, i) => `{% ${i === 0 ? "if" : "elif"} item == '${id}' %}${cleanLabel(labels[id] ?? id)}`,
  )

  return `${branches.join("")}{% else %}{{ item }}{% endif %}`
}

function choicesOf(config: JsonObject): string[] {
  return Array.isArray(config.choices)
    ? config.choices.filter((c): c is string => typeof c === "string")
    : []
}

function languageTexts(spec: JsonObject, responseId: string): Record<string, string> {
  const text = asObject(specResponse(spec, responseId).text)
  const out: Record<string, string> = {}

  for (const [language, channels] of Object.entries(text)) {
    const value = asObject(channels)[CHANNEL]

    if (typeof value === "string") out[language] = value
  }

  return out
}

interface ReadAnswersInput {
  config: JsonObject
  spec: JsonObject
}

/** The answers of a fixed-choice CHOOSE: values with their labels, per language. */
export function readAnswers({ config, spec }: ReadAnswersInput): Answers {
  const ids = choicesOf(config)
  const responseId = typeof config.choice_labels === "string" ? config.choice_labels : null
  const texts = responseId ? languageTexts(spec, responseId) : {}
  const parsed: Record<string, Record<string, string>> = {}
  let generated = true

  for (const [language, text] of Object.entries(texts)) {
    // A hand-written lookup still names the buttons (the card reads it the same way); only a
    // template this module wrote is rewritten when the answers change.
    if (readLabelsTemplate(text) === null) generated = false

    const labels = readLabelMap(text)

    if (Object.keys(labels).length > 0) parsed[language] = labels
  }

  if (responseId && Object.keys(texts).length === 0) generated = false

  const base = parsed[DEFAULT_LANGUAGE] ?? {}
  const answers = ids.map((id) => ({ id, label: base[id] ?? id }))
  const translations: Record<string, Record<string, string>> = {}

  for (const [language, labels] of Object.entries(parsed)) {
    if (language !== DEFAULT_LANGUAGE) translations[language] = labels
  }

  return { answers, translations, generated }
}

/** A new answer's value: its label as an id, unique among the others. */
export function answerId(label: string, taken: readonly string[]): string {
  return uniqueId(slugOf({ name: label, fallback: "answer" }), taken)
}

interface LabelsResponseIdInput {
  nodeId: string
  config: JsonObject
  responses: readonly string[]
}

/** The response id holding the labels of CHOOSE `nodeId`: its `choice_labels`, else a new unique `<node>_answers`. */
export function labelsResponseId({ nodeId, config, responses }: LabelsResponseIdInput): string {
  if (typeof config.choice_labels === "string" && config.choice_labels !== "")
    return config.choice_labels

  return uniqueId(`${machineId({ text: nodeId, fallback: "question" })}_answers`, responses)
}

interface WriteAnswersInput {
  config: JsonObject
  spec: JsonObject
  nodeId: string
  answers: readonly Answer[]
  translations: Readonly<Record<string, Readonly<Record<string, string>>>>
}

/**
 * Write `answers` (and their translations) into the node and the document: `choices` holds the
 * values, the labels response holds one generated template per language that has labels.
 * Returns the node config and the document's `responses` section.
 */
export function writeAnswers({ config, spec, nodeId, answers, translations }: WriteAnswersInput): {
  config: JsonObject
  responses: JsonObject
} {
  const responses = specResponses(spec)
  const ids = answers.map((a) => a.id)
  const responseId = labelsResponseId({ nodeId, config, responses: Object.keys(responses) })
  const english = Object.fromEntries(answers.map((a) => [a.id, a.label]))
  const text: JsonObject = {}
  const base = labelsTemplate(ids, english)

  if (base !== null) text[DEFAULT_LANGUAGE] = { [CHANNEL]: base }

  for (const [language, labels] of Object.entries(translations)) {
    if (language === DEFAULT_LANGUAGE) continue

    const known = ids.filter((id) => (labels[id] ?? "").trim() !== "")

    if (known.length === 0) continue

    const merged = Object.fromEntries(
      ids.map((id) => [id, labels[id]?.trim() ? labels[id] : (english[id] ?? id)]),
    )
    const template = labelsTemplate(ids, merged)

    if (template !== null) text[language] = { [CHANNEL]: template }
  }

  const previous = asObject(responses[responseId])
  const mergedText: JsonObject = { ...asObject(previous.text), ...text }
  const response: JsonObject = {
    mode: "TEMPLATE",
    evidence: [],
    fallback: null,
    instructions: null,
    ...previous,
    text: mergedText,
  }

  // A language whose labels were all removed falls back to English again.
  for (const language of Object.keys(asObject(previous.text))) {
    if (!(language in text)) delete mergedText[language]
  }

  const nextConfig: JsonObject = {
    ...config,
    choices: ids,
    choice_labels: ids.length > 0 ? responseId : null,
  }
  const nextResponses: JsonObject = { ...responses }

  if (ids.length > 0) nextResponses[responseId] = response
  else delete nextResponses[responseId]

  return { config: nextConfig, responses: nextResponses }
}

/** The exit of one typed answer: `choice.<value>`, the engine's and the canvas's scheme. */
export { CHOICE_PREFIX }

export function choiceExit(id: string): string {
  return `${CHOICE_PREFIX}${id}`
}

/** The CHOOSE's own exits: one per typed answer, then one per extra option. */
export function chooseExitLabels(config: JsonObject): string[] {
  const extras = Array.isArray(config.extra_options) ? config.extra_options : []

  return [
    ...answerExits(config.choices),
    ...extras.flatMap((o) => {
      const id = asObject(o).id

      return typeof id === "string" && id !== "" ? [`option.${id}`] : []
    }),
  ]
}

/**
 * The question's exits after answers changed: the exits of removed answers go (an exit for a
 * value the question no longer offers could never be taken). Null when nothing changes.
 */
export function pruneAnswerExits(
  labels: readonly OutgoingLabel[],
  ids: readonly string[],
): OutgoingLabel[] | null {
  const keep = new Set(ids.map(choiceExit))
  const next = labels.filter((g) => !g.label.startsWith(CHOICE_PREFIX) || keep.has(g.label))

  return next.length === labels.length ? null : next
}
