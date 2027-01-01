/** How a typed name becomes a settings key. Pure. */

const NOT_KEY_CHARACTERS = /[^A-Za-z0-9_]+/g
const EDGE_UNDERSCORES = /^_+|_+$/g

/** A typed name as a key: spaces and other characters become `_` ("customer ref" → `customer_ref`). */
export function keyFromText(text: string): string {
  return text.trim().replace(NOT_KEY_CHARACTERS, "_").replace(EDGE_UNDERSCORES, "")
}
