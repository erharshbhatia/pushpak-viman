/**
 * Extra buttons on a CHOOSE, like answers: the author types
 * what a button says ("Main menu"); its id is generated from those words once (`main_menu`) and
 * never shown, and its words go in a response of their own (`<node>_main_menu_button`), one
 * text per language. A button is saved only once it has words, so an empty label never reaches
 * the engine (it failed the first question of the test chat). Each button leaves by its own
 * exit, `option.<id>`. Engine-generic. Pure.
 */

import type { OutgoingLabel } from "@/entities/flow"
import { slugOf, uniqueId, specResponses } from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { messageText, otherUsers, withMessageText } from "../inline/message"

/** The exit label prefix of an extra button. */
export const OPTION_PREFIX = "option."
const DEFAULT_LANGUAGE = "en"

/** An extra button of a list: its id, its response and its English words. */
export interface ExtraButton {
  id: string
  /** The response holding its words. */
  label: string
  /** Its words in English ('' when the response is missing or empty). */
  text: string
}

interface ReadExtrasInput {
  config: JsonObject
  spec: JsonObject
}

/** The extra buttons a node config lists, with their English words. */
export function readExtras({ config, spec }: ReadExtrasInput): ExtraButton[] {
  const list = Array.isArray(config.extra_options) ? config.extra_options : []

  return list.map((raw) => {
    const option = asObject(raw)
    const id = typeof option.id === "string" ? option.id : ""
    const label = typeof option.label === "string" ? option.label : ""

    return { id, label, text: label ? messageText({ spec, responseId: label }) : "" }
  })
}

/** A new button's id: its words as an id, unique among the answers and the other buttons. */
export function extraId(text: string, config: JsonObject): string {
  const taken = [
    ...(Array.isArray(config.choices)
      ? config.choices.filter((c): c is string => typeof c === "string")
      : []),
    ...readExtrasIds(config),
  ]

  return uniqueId(slugOf({ name: text, fallback: "button" }), taken)
}

function readExtrasIds(config: JsonObject): string[] {
  const list = Array.isArray(config.extra_options) ? config.extra_options : []

  return list.flatMap((o) => {
    const id = asObject(o).id

    return typeof id === "string" && id !== "" ? [id] : []
  })
}

interface ExtraResponseIdInput {
  nodeId: string
  id: string
  spec: JsonObject
}

/** The response of a new button: `<node>_<id>_button`, unique among the responses. */
export function extraResponseId({ nodeId, id, spec }: ExtraResponseIdInput): string {
  return uniqueId(
    `${slugOf({ name: nodeId, fallback: "step" })}_${id}_button`,
    Object.keys(specResponses(spec)),
  )
}

interface AddExtraInput {
  config: JsonObject
  spec: JsonObject
  nodeId: string
  text: string
}

/** Node config and document with a new button saying `text` (nothing when `text` is blank). */
export function addExtra({
  config,
  spec,
  nodeId,
  text,
}: AddExtraInput): { config: JsonObject; spec: JsonObject; id: string } | null {
  const words = text.trim()

  if (words === "") return null

  const id = extraId(words, config)
  const label = extraResponseId({ nodeId, id, spec })
  const list = Array.isArray(config.extra_options) ? config.extra_options : []

  return {
    id,
    config: { ...config, extra_options: [...list, { id, label }] },
    spec: withMessageText({ spec, responseId: label, language: DEFAULT_LANGUAGE, text: words }),
  }
}

interface WithExtraTextInput {
  spec: JsonObject
  extra: ExtraButton
  language: string
  text: string
}

/** The document with button `extra`'s words in `language` (a blank English text is refused). */
export function withExtraText({ spec, extra, language, text }: WithExtraTextInput): JsonObject {
  if (language === DEFAULT_LANGUAGE && text.trim() === "") return spec

  return withMessageText({
    spec,
    responseId: extra.label,
    language,
    text: language === DEFAULT_LANGUAGE ? text.trim() : text,
  })
}

interface RemoveExtraInput {
  config: JsonObject
  spec: JsonObject
  nodeId: string
  id: string
  labels: readonly OutgoingLabel[]
}

/** Node config, document and exits without button `id` (its exit goes too, and its response unless another step uses it). */
export function removeExtra({ config, spec, nodeId, id, labels }: RemoveExtraInput): {
  config: JsonObject
  spec: JsonObject
  labels: OutgoingLabel[] | null
} {
  const list = Array.isArray(config.extra_options) ? config.extra_options : []
  const gone = list.map(asObject).find((o) => o.id === id)
  const kept = list.filter((o) => asObject(o).id !== id)
  const responses = { ...asObject(spec.responses) }
  const response = typeof gone?.label === "string" ? gone.label : null

  // The words go with the button unless another step uses them too.
  if (response && otherUsers({ spec, responseId: response, nodeId }).length === 0)
    delete responses[response]

  const exit = `${OPTION_PREFIX}${id}`
  const nextLabels = labels.filter((g) => g.label !== exit)

  return {
    config: { ...config, extra_options: kept },
    spec: { ...spec, responses },
    labels: nextLabels.length === labels.length ? null : nextLabels,
  }
}

interface EmptyExtrasInput {
  config: JsonObject
  spec: JsonObject
}

/** Buttons with no words or no id: the author is asked to fill or remove them. */
export function emptyExtras({ config, spec }: EmptyExtrasInput): ExtraButton[] {
  return readExtras({ config, spec }).filter((e) => e.id === "" || e.text.trim() === "")
}
