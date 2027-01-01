/**
 * A message template as the author sees it: plain text with
 * customer details as chips. The template (graph-format §8, Jinja in the engine's sandbox) is
 * still what is stored; this module cuts it into parts and writes the parts back, losslessly:
 * `serializeParts(parseTemplate(t)) === t` for every `t`.
 *
 * Parts:
 * - `text`: the author's words.
 * - `detail`: one `{{ … }}` output; a plain path (`ctx.account.account_id`, optionally with one filter:
 *   `{{ ctx.due_date | date }}`) is named by its path, a lookup of labels by its labels, anything else as a formula's value.
 * - `words`: a coded value said in words, the chain the Insert menu writes for a value with
 *   labels: `{% if P == 'A' %}Label A{% elif P == 'B' %}Label B{% else %}{{ P }}{% endif %}`.
 * - `when`: a line shown only when a detail is known, as the automatic agent note writes it:
 *   `{% if P is defined %}Words: {{ P }}{% endif %}`.
 * - `tag`: any other `{% … %}` tag (kept, shown as a small chip).
 *
 * Pure and engine-generic.
 */
import { defined } from "@/shared/lib/defined"

/** One part of a message template: plain text, or a chip for what it inserts. */
export type TemplatePart =
  | { kind: "text"; text: string }
  | { kind: "detail"; source: string; path: string | null; filter: string | null }
  | { kind: "words"; source: string; path: string; labels: Record<string, string> }
  | { kind: "when"; source: string; path: string; inner: TemplatePart[] }
  | { kind: "tag"; source: string; body: string }

type Token =
  | { kind: "text"; text: string }
  | { kind: "out"; source: string; body: string }
  | { kind: "tag"; source: string; body: string }

const PATH = String.raw`[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*`
const OUTPUT = new RegExp(String.raw`^(${PATH})(?:\s*\|\s*([a-z_]+))?$`)
const IF_EQUALS = new RegExp(String.raw`^(?:if|elif)\s+(${PATH})\s*==\s*'([^'\\]*)'$`)
const IF_DEFINED = new RegExp(String.raw`^if\s+(${PATH})\s+is\s+defined$`)

/** Cut a template into text, `{{ … }}` outputs and `{% … %}` tags (an unclosed one stays text). */
function tokenize(text: string): Token[] {
  const out: Token[] = []
  let buffer = ""
  let at = 0

  while (at < text.length) {
    const open = text.slice(at, at + 2)

    if (open === "{{" || open === "{%") {
      const close = open === "{{" ? "}}" : "%}"
      const end = text.indexOf(close, at + 2)

      if (end >= 0) {
        if (buffer) out.push({ kind: "text", text: buffer })

        buffer = ""
        const source = text.slice(at, end + 2)
        const body = text
          .slice(at + 2, end)
          .replace(/^-|-$/g, "")
          .trim()

        out.push(open === "{{" ? { kind: "out", source, body } : { kind: "tag", source, body })
        at = end + 2
        continue
      }
    }

    buffer += text[at]
    at += 1
  }

  if (buffer) out.push({ kind: "text", text: buffer })

  return out
}

function detailOf(token: { source: string; body: string }): TemplatePart {
  const match = OUTPUT.exec(token.body)

  return {
    kind: "detail",
    source: token.source,
    path: match ? defined(match[1], "match[1]") : null,
    filter: match ? (match[2] ?? null) : null,
  }
}

/** A words chain starting at `tokens[start]` (an `if P == '…'` tag), or null. */
function wordsAt(
  tokens: readonly Token[],
  start: number,
): { part: TemplatePart; next: number } | null {
  const first = tokens[start]

  if (first?.kind !== "tag") return null

  const head = IF_EQUALS.exec(first.body)

  if (!head || !first.body.startsWith("if")) return null

  const path = defined(head[1], "head[1]")
  const labels: Record<string, string> = {}
  let value = defined(head[2], "head[2]")
  let i = start + 1
  let source = first.source

  for (;;) {
    const label = tokens[i]
    let words = ""

    if (label?.kind === "text") {
      words = label.text
      source += label.text
      i += 1
    }

    labels[value] = words
    const tag = tokens[i]

    if (tag?.kind !== "tag") return null

    source += tag.source
    i += 1

    if (tag.body.startsWith("elif")) {
      const m = IF_EQUALS.exec(tag.body)

      if (!m || m[1] !== path) return null

      value = defined(m[2], "m[2]")
      continue
    }

    if (tag.body === "else") {
      const fallback = tokens[i]
      const end = tokens[i + 1]

      if (
        fallback?.kind !== "out" ||
        fallback.body !== path ||
        end?.kind !== "tag" ||
        end.body !== "endif"
      )
        return null

      source += fallback.source + end.source

      return { part: { kind: "words", source, path, labels }, next: i + 2 }
    }

    if (tag.body === "endif") return { part: { kind: "words", source, path, labels }, next: i }

    return null
  }
}

/** A "when known" line starting at `tokens[start]` (`if P is defined`), or null. */
function whenAt(
  tokens: readonly Token[],
  start: number,
): { part: TemplatePart; next: number } | null {
  const first = tokens[start]

  if (first?.kind !== "tag") return null

  const head = IF_DEFINED.exec(first.body)

  if (!head) return null

  const inner: TemplatePart[] = []
  let source = first.source

  for (let i = start + 1; i < tokens.length; i++) {
    const token = defined(tokens[i], "tokens[i]")

    source += token.kind === "text" ? token.text : token.source

    if (token.kind === "text") inner.push({ kind: "text", text: token.text })
    else if (token.kind === "out") inner.push(detailOf(token))
    else if (token.body === "endif")
      return {
        part: { kind: "when", source, path: defined(head[1], "head[1]"), inner },
        next: i + 1,
      }
    else return null
  }

  return null
}

/** A message template split into text and chips. */
export function parseTemplate(text: string): TemplatePart[] {
  const tokens = tokenize(text)
  const parts: TemplatePart[] = []

  for (let i = 0; i < tokens.length;) {
    const token = defined(tokens[i], "tokens[i]")

    if (token.kind === "text") {
      parts.push({ kind: "text", text: token.text })
      i += 1
    } else if (token.kind === "out") {
      parts.push(detailOf(token))
      i += 1
    } else {
      const grouped = wordsAt(tokens, i) ?? whenAt(tokens, i)

      if (grouped) {
        parts.push(grouped.part)
        i = grouped.next
      } else {
        parts.push({ kind: "tag", source: token.source, body: token.body })
        i += 1
      }
    }
  }

  return parts
}

/** A part as the template text writes it. */
export function partSource(part: TemplatePart): string {
  return part.kind === "text" ? part.text : part.source
}

interface DetailSourceInput {
  path: string
  filter?: string | null
}

/** `{{ path }}` or `{{ path | filter }}`. */
export function detailSource({ path, filter }: DetailSourceInput): string {
  return filter ? `{{ ${path} | ${filter} }}` : `{{ ${path} }}`
}

/** Characters that cannot sit in a label inside the generated chain, replaced by plain ones. */
function cleanWords(label: string): string {
  return label.replace(/[{}]/g, (c) => (c === "{" ? "(" : ")")).replace(/%/g, " percent")
}

/**
 * A coded value said in words ("Technician assigned", not
 * `TECHNICIAN_ALLOCATED`): one branch per known value, the value itself for any other.
 */
export function wordsSource(path: string, labels: Readonly<Record<string, string>>): string {
  const values = Object.keys(labels).filter((v) => !/['\\]/.test(v))

  if (values.length === 0) return detailSource({ path })

  const branches = values.map(
    (v, i) =>
      `{% ${i === 0 ? "if" : "elif"} ${path} == '${v}' %}${cleanWords(defined(labels[v], "labels[v]"))}`,
  )

  return `${branches.join("")}{% else %}{{ ${path} }}{% endif %}`
}
