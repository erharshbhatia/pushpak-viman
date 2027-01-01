/**
 * Inline help text: `code`, **bold**, and links `[label](topic#anchor)` to other guide
 * entries. Parsed into segments the renderer draws; flattened to plain words for search.
 * Pure: no React.
 */
import { unreachable } from "@/shared/lib/unreachable"

import type { Block, HelpEntry, HelpRef, HelpTopic } from "../model/types"

/** A run of inline text; `at` is where it starts in the source, a stable key for drawing it. */
export type Segment =
  | { kind: "text"; text: string; at: number }
  | { kind: "code"; text: string; at: number }
  | { kind: "bold"; text: string; at: number }
  | { kind: "link"; text: string; ref: HelpRef; at: number }

const INLINE = /`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\(([a-z0-9-]+)(?:#([^)\s]+))?\)/g

/** Inline help text split into plain, code, bold and link segments. */
export function parseInline(text: string): Segment[] {
  const segments: Segment[] = []
  let last = 0

  for (const match of text.matchAll(INLINE)) {
    const at = match.index

    if (at > last) segments.push({ kind: "text", text: text.slice(last, at), at: last })

    const [, codeText, bold, label, topic, anchor] = match

    if (codeText !== undefined) segments.push({ kind: "code", text: codeText, at })
    else if (bold !== undefined) segments.push({ kind: "bold", text: bold, at })
    else if (label !== undefined && topic !== undefined)
      segments.push({
        kind: "link",
        text: label,
        ref: anchor === undefined ? { topic } : { topic, anchor },
        at,
      })

    last = at + match[0].length
  }

  if (last < text.length) segments.push({ kind: "text", text: text.slice(last), at: last })

  return segments
}

/** Text without markup. */
export function plain(text: string): string {
  return parseInline(text)
    .map((s) => s.text)
    .join("")
}

/** Every inline text of a block (live blocks have none; their data is the catalog's). */
export function blockTexts(block: Block): string[] {
  switch (block.kind) {
    case "p":
    case "note":
    case "code":
      return [block.text]
    case "list":
    case "ordered":
      return [...block.items]
    case "table":
      return [...block.head, ...block.rows.flat()]
    case "example":
      return [block.yaml, ...(block.note ? [block.note] : [])]
    case "mistakes":
      return block.items.flatMap((m) => (m.code ? [m.code, m.text] : [m.text]))
    case "live":
      return []
    default:
      return unreachable(block)
  }
}

/** Every link in a topic's summary and entries (for the link check in unit tests). */
export function linksOf(topic: HelpTopic): HelpRef[] {
  const texts = [
    topic.summary,
    ...topic.entries.flatMap((e: HelpEntry) => e.blocks.flatMap(blockTexts)),
  ]

  return texts.flatMap((t) => parseInline(t).flatMap((s) => (s.kind === "link" ? [s.ref] : [])))
}

export { textKeys } from "@/shared/lib/text-keys"
