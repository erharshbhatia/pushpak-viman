/**
 * The text values a flow already compares against ("Gold", "Open"): every quoted value on the
 * other side of `==`, `!=` or inside `in [...]` in any expression of the document. Offered as
 * suggestions where an author types a value to compare, so the same word is spelled the same
 * way twice. Pure; engine-generic.
 */
import { asObject, type JsonObject } from "@/shared/lib/json"

const QUOTED = String.raw`(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')`
const COMPARED = new RegExp(String.raw`(?:==|!=)\s*${QUOTED}|${QUOTED}\s*(?:==|!=)`, "g")
const MEMBER = new RegExp(String.raw`\bin\s*\[([^\]]*)\]`, "g")
const ANY_QUOTED = new RegExp(QUOTED, "g")

function strings(value: unknown, out: string[]): void {
  if (typeof value === "string") out.push(value)
  else if (Array.isArray(value)) value.forEach((v) => strings(v, out))
  else if (value && typeof value === "object") Object.values(value).forEach((v) => strings(v, out))
}

interface AddInput {
  quoted: string | undefined
  single: string | undefined
}

/** The compared text values of `spec`, in first-seen order, without repeats. */
export function usedValues(spec: JsonObject): string[] {
  const texts: string[] = []

  strings(asObject(spec.nodes), texts)
  const found = new Set<string>()
  const add = ({ quoted, single }: AddInput) => {
    const v = quoted ?? single

    if (v !== undefined && v.trim() !== "") found.add(v)
  }

  for (const text of texts) {
    if (!/==|!=|\bin\s*\[/.test(text)) continue

    for (const m of text.matchAll(COMPARED)) add({ quoted: m[1] ?? m[3], single: m[2] ?? m[4] })

    for (const m of text.matchAll(MEMBER)) {
      for (const q of (m[1] ?? "").matchAll(ANY_QUOTED)) add({ quoted: q[1], single: q[2] })
    }
  }

  return [...found]
}
