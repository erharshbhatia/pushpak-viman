/**
 * The button labels of a fixed-choice CHOOSE, read from its `choice_labels` template (one
 * reader for the canvas card and the node panel, so both show the same words). Two shapes:
 *
 * - the template the answers editor generates:
 *   `{% if item == 'no_power' %}No power{% elif … %}…{% else %}{{ item }}{% endif %}`;
 * - a hand-written lookup (stored graphs): `{{ {'1': '1 - Poor', '5': '5 - Excellent'}[item] }}`.
 *
 * Engine-generic. Pure.
 */
import { defined } from "@/shared/lib/defined"

const BRANCH =
  /\{% (?:if|elif) item == '([A-Za-z0-9_]+)' %\}([\s\S]*?)(?=\{% (?:elif|else|endif)[^%]*%\})/g
const SHAPE =
  /^(\{% (?:if|elif) item == '[A-Za-z0-9_]+' %\}[^{}%]*)+\{% else %\}\{\{ item \}\}\{% endif %\}$/
const LOOKUP_ENTRY = /['"]([\w-]+)['"]\s*:\s*['"]([^'"]+)['"]/g

/** value → label from a generated template, or null when `text` is not one. */
export function readLabelsTemplate(text: string): Record<string, string> | null {
  if (!SHAPE.test(text.trim())) return null

  const out: Record<string, string> = {}

  for (const match of text.trim().matchAll(BRANCH))
    out[defined(match[1], "match[1]")] = defined(match[2], "match[2]")

  return out
}

/** value → label from either shape (an empty map when the text has neither). */
export function readLabelMap(text: string): Record<string, string> {
  const generated = readLabelsTemplate(text)

  if (generated) return generated

  const out: Record<string, string> = {}

  for (const [, key, label] of text.matchAll(LOOKUP_ENTRY))
    out[defined(key, "key")] = defined(label, "label")

  return out
}
