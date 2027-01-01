/**
 * The graph checksum as the engine computes it, for the round-trip proof.
 * `engine.runtime.graphs.spec_checksum` is the sha256 of
 * `json.dumps(spec, sort_keys=True, separators=(",", ":"))`; `engine.domain.graph_check.
 * candidate_checksum` is the same over `{"spec": spec, "scenarios": scenarios}` (what a check and
 * the publish gate key on). Python's `json.dumps` escapes every non-ASCII character as `\uXXXX`
 * (`ensure_ascii`), which `JSON.stringify` does not, so strings are written the Python way here.
 * `flow-roundtrip.spec.ts` first checks this function against the `checksum` the API returns for
 * every published version, so a test that uses it uses the engine's own number.
 */
import { createHash } from "node:crypto"

import { isObject } from "@/shared/lib/guards"

function pythonString(value: string): string {
  return JSON.stringify(value).replace(
    /[\u0080-￿]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`,
  )
}

/** `json.dumps(value, sort_keys=True, separators=(",", ":"))`. */
export function pythonCanonical(value: unknown): string {
  if (value === null) return "null"

  if (Array.isArray(value)) return `[${value.map(pythonCanonical).join(",")}]`

  switch (typeof value) {
    case "string":
      return pythonString(value)
    case "boolean":
      return value ? "true" : "false"
    case "number":
      if (!Number.isFinite(value)) throw new Error(`not JSON: ${value}`)

      return String(value)
    case "object": {
      if (!isObject(value)) throw new Error("not JSON: an object that is not a plain record")

      const object = value
      const keys = Object.keys(object)
        .filter((k) => object[k] !== undefined)
        .toSorted()

      return `{${keys.map((k) => `${pythonString(k)}:${pythonCanonical(object[k])}`).join(",")}}`
    }

    default:
      throw new Error(`not JSON: ${typeof value}`)
  }
}

const sha256 = (text: string) => createHash("sha256").update(text).digest("hex")

/** `spec_checksum(spec)`: the `graph.checksum` of a published version. */
export const specChecksum = (spec: unknown): string => sha256(pythonCanonical(spec))

/** `candidate_checksum(spec, scenarios)`: what a check of a draft is keyed by. */
export const candidateChecksum = (spec: unknown, scenarios: unknown): string =>
  sha256(pythonCanonical({ spec, scenarios }))

/**
 * Every path where `a` and `b` differ, dotted (`nodes.ask.edges.yes`), down to the first level
 * that is added, removed or changed. Arrays are compared as whole values.
 */
export function changedPaths(a: unknown, b: unknown, at = ""): string[] {
  if (isObject(a) && isObject(b)) {
    const keys = [...new Set([...Object.keys(a), ...Object.keys(b)])].toSorted()

    return keys.flatMap((k) => changedPaths(a[k], b[k], at ? `${at}.${k}` : k))
  }

  return pythonCanonical(a ?? null) === pythonCanonical(b ?? null) ? [] : [at || "(root)"]
}
