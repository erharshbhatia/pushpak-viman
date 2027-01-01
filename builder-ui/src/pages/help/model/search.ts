import type { HelpRef, HelpTopic } from "@/features/help"
import { blockTexts, plain } from "@/features/help/guide"
import { defined } from "@/shared/lib/defined"
/**
 * Guide search: every word of the query must appear in an entry (its title, keywords, text,
 * or its topic's title), or one of its synonyms (authors say "go live" and "test", the
 * reference says "publish", "activate", "scenario"); matches in titles rank first. Pure.
 */
import { lookup } from "@/shared/lib/guards"

export interface SearchHit {
  ref: HelpRef
  topicTitle: string
  title: string
  snippet: string
  score: number
}

interface Indexed {
  ref: HelpRef
  topicTitle: string
  title: string
  titleText: string
  /** The entry's own title and keywords: a whole-phrase match there ranks first. */
  ownText: string
  bodyText: string
  body: string
}

const normal = (text: string) => text.toLowerCase().replace(/\s+/g, " ")

/** Words an author uses → the words the guide may use for the same thing. */
export const SYNONYMS = {
  live: ["publish", "activate", "active"],
  release: ["publish", "activate"],
  launch: ["publish", "activate"],
  ship: ["publish", "activate"],
  test: ["scenario", "check", "preview"],
  tests: ["scenarios", "checks"],
  try: ["preview", "chat"],
  undo: ["roll back", "rollback", "activate"],
  rollback: ["roll back", "undo"],
  step: ["node"],
  steps: ["nodes"],
} satisfies Record<string, readonly string[]>

interface HoldsInput {
  text: string
  word: string
}

/** Whether `text` holds `word` or one of its synonyms. */
function holds({ text, word }: HoldsInput): boolean {
  return text.includes(word) || (lookup(SYNONYMS, word) ?? []).some((s) => text.includes(s))
}

export function buildIndex(topics: readonly HelpTopic[]): Indexed[] {
  return topics.flatMap((topic) => [
    {
      ref: { topic: topic.id },
      topicTitle: topic.title,
      title: topic.title,
      titleText: normal(topic.title),
      ownText: "",
      bodyText: normal(plain(topic.summary)),
      body: plain(topic.summary),
    },
    ...topic.entries.map((entry) => {
      const body = entry.blocks.flatMap(blockTexts).map(plain).join(" ")

      return {
        ref: { topic: topic.id, anchor: entry.anchor },
        topicTitle: topic.title,
        title: entry.title,
        titleText: normal(`${topic.title} ${entry.title} ${(entry.keywords ?? []).join(" ")}`),
        ownText: normal(`${entry.title} | ${(entry.keywords ?? []).join(" | ")}`),
        bodyText: normal(body),
        body,
      }
    }),
  ])
}

interface SnippetInput {
  body: string
  word: string
}

function snippet({ body, word }: SnippetInput): string {
  const at = body.toLowerCase().indexOf(word)

  if (at < 0) return body.slice(0, 140)

  const start = Math.max(0, at - 50)

  return `${start > 0 ? "…" : ""}${body.slice(start, start + 140)}${start + 140 < body.length ? "…" : ""}`
}

interface SearchInput {
  index: readonly Indexed[]
  query: string
  limit?: number
}

export function search({ index, query, limit = 30 }: SearchInput): SearchHit[] {
  const words = normal(query).trim().split(" ").filter(Boolean)

  if (words.length === 0) return []

  const hits: SearchHit[] = []

  for (const item of index) {
    let score = 0
    let all = true

    for (const word of words) {
      const inTitle = holds({ text: item.titleText, word })
      const inBody = holds({ text: item.bodyText, word })

      if (!inTitle && !inBody) {
        all = false
        break
      }

      score += inTitle ? 10 : 1

      if (normal(item.title) === word) score += 20
    }

    if (!all) continue

    if (words.length > 1 && item.ownText.includes(words.join(" "))) score += 30

    hits.push({
      ref: item.ref,
      topicTitle: item.topicTitle,
      title: item.title,
      snippet: snippet({ body: item.body, word: defined(words[0], "words[0]") }),
      score,
    })
  }

  return hits
    .toSorted((a, b) => b.score - a.score || a.title.localeCompare(b.title))
    .slice(0, limit)
}
