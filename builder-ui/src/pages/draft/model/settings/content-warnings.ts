/**
 * Plain warnings for content that saves but would not work: a way to start with no name or nothing
 * customers might say, an intent id with spaces,
 * an empty message, a language key that is not a language, a channel the tenant does not
 * have. Shown on the Settings page in words. Pure.
 */

import {
  channelLabel,
  unknownChannels,
  humanizeId as humanize,
  INTENT_ID,
  nameOf,
  stringList,
  specResponses,
} from "@/entities/flow"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unknownLanguages } from "@/shared/lib/languages"

/** Which part of the Settings page a warning belongs to. */
export type WarningArea = "start" | "where" | "messages"

/** One plain warning, shown in its area of the Settings page. */
export interface ContentWarning {
  area: WarningArea
  message: string
}

function hasText(value: JsonValue | undefined): boolean {
  if (typeof value === "string") return value.trim() !== ""

  if (Array.isArray(value)) return value.some(hasText)

  if (value !== null && typeof value === "object") return Object.values(value).some(hasText)

  return false
}

function intentWarnings(spec: JsonObject): ContentWarning[] {
  const out: ContentWarning[] = []
  const intents = Array.isArray(spec.intents) ? spec.intents : []

  intents.forEach((raw, index) => {
    const intent = asObject(raw)
    const name = nameOf(intent).trim()
    const label = name ? `"${name}"` : `Way to start ${index + 1}`

    if (!name)
      out.push({ area: "start", message: `${label} has no name: say what the customer wants.` })

    const examples = asObject(intent.examples)

    if (!hasText(examples) && stringList(intent.buttons).length === 0) {
      out.push({
        area: "start",
        message: `${label} has nothing customers might say and is not on the menu.`,
      })
    }

    const id = typeof intent.id === "string" ? intent.id : ""

    if (!INTENT_ID.test(id)) {
      out.push({
        area: "start",
        message: `${label} has an id with spaces or other characters ("${id}"); give it a name and it is fixed.`,
      })
    }

    for (const key of unknownLanguages(Object.keys(examples))) {
      out.push({
        area: "start",
        message: `${label}: "${key}" is not a language; pick one from the list.`,
      })
    }
  })

  return out
}

function messageWarnings(spec: JsonObject): ContentWarning[] {
  const out: ContentWarning[] = []

  for (const [key, raw] of Object.entries(specResponses(spec))) {
    const response = asObject(raw)
    const name = humanize(key)
    const said = hasText(response.text) || hasText(response.fallback)

    if (response.mode === "LLM_PHRASED") {
      if (!said && !hasText(response.instructions)) {
        out.push({
          area: "messages",
          message: `The AI-worded message "${name}" is empty: the customer would get nothing.`,
        })
      } else if (!hasText(response.fallback)) {
        out.push({
          area: "messages",
          message: `The AI-worded message "${name}" has no fixed wording to fall back on.`,
        })
      }
    } else if (!said) {
      out.push({ area: "messages", message: `The message "${name}" is empty.` })
    }

    for (const field of ["text", "fallback"] as const) {
      for (const language of unknownLanguages(Object.keys(asObject(response[field])))) {
        out.push({
          area: "messages",
          message: `The message "${name}": "${language}" is not a language.`,
        })
      }
    }
  }

  return out
}

/** Every warning for `spec`; `channels` are the tenant's channels (upper case). */
export function contentWarnings(spec: JsonObject, channels: readonly string[]): ContentWarning[] {
  const declared = stringList(asObject(spec.requires).channels)
  const where = unknownChannels({ declared, known: channels }).map((c) => ({
    area: "where" as const,
    message: `"${channelLabel(c)}" is not one of your channels, so customers there never reach this workflow.`,
  }))

  return [...intentWarnings(spec), ...where, ...messageWarnings(spec)]
}
