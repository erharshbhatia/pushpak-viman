import { MagnifyingGlassIcon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"

import { helpHref } from "@/features/help"
import { HELP_TOPICS } from "@/features/help/guide"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/shared/ui/empty"

import { buildIndex, search } from "../model/search"
import { GuideHeader } from "./GuideHeader"

/** The search index over the guide, built on first use and kept: the topics never change. */
let helpIndex: ReturnType<typeof buildIndex> | null = null

function guideIndex(): ReturnType<typeof buildIndex> {
  helpIndex ??= buildIndex(HELP_TOPICS)

  return helpIndex
}

/** Guide · search results: the entries that hold every word, best first. */
export function SearchResults({ query }: { query: string }) {
  const index = guideIndex()
  const hits = search({ index, query })
  const words = query.trim().toLowerCase().split(/\s+/)

  if (hits.length === 0)
    return (
      <div className="flex max-w-[760px] flex-col gap-6" data-testid="help-results">
        <div className="rounded-lg border border-border bg-surface">
          <Empty className="py-10">
            <EmptyHeader className="gap-1.5">
              <EmptyMedia variant="icon">
                <MagnifyingGlassIcon />
              </EmptyMedia>
              <EmptyTitle className="pt-1.5 text-md leading-md">
                Nothing matches “{query.trim()}”
              </EmptyTitle>
              <EmptyDescription>
                Try fewer or other words: a field name, a card, or a code like V010.
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        </div>
      </div>
    )

  return (
    <div className="flex flex-col gap-6" data-testid="help-results">
      <GuideHeader title={`Results for “${query.trim()}”`}>
        {hits.length === 1 ? "1 entry matches." : `${hits.length} entries match.`} Open one to land
        on that spot in its topic.
      </GuideHeader>
      <ol className="flex max-w-[760px] flex-col rounded-lg border border-border bg-surface px-5 py-2 md:px-9">
        {hits.map((hit) => (
          <li
            key={`${hit.ref.topic}#${hit.ref.anchor ?? ""}`}
            data-testid="help-hit"
            className="flex flex-col gap-1 py-4.5 not-last:border-b not-last:border-border"
          >
            <div className="flex flex-wrap items-baseline gap-x-2">
              <Link
                to={helpHref(hit.ref)}
                className="text-base leading-sm font-medium text-primary hover:underline"
              >
                {hit.title}
              </Link>
              <span className="text-sm leading-[18px] text-text-tertiary">in {hit.topicTitle}</span>
            </div>
            <p className="text-sm leading-sm text-text-secondary">
              <Marked text={hit.snippet} words={words} />
            </p>
          </li>
        ))}
      </ol>
    </div>
  )
}

/** `text` with each searched word made bold, so the reason for the match shows. */
function Marked({ text, words }: { text: string; words: readonly string[] }) {
  const escaped = words.flatMap((word) =>
    word ? [word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")] : [],
  )

  if (escaped.length === 0) return text

  const pattern = new RegExp(`(${escaped.join("|")})`, "gi")
  const parts: { at: number; text: string; match: boolean }[] = []
  let last = 0

  for (const found of text.matchAll(pattern)) {
    if (found.index > last)
      parts.push({ at: last, text: text.slice(last, found.index), match: false })

    parts.push({ at: found.index, text: found[0], match: true })
    last = found.index + found[0].length
  }

  if (last < text.length) parts.push({ at: last, text: text.slice(last), match: false })

  return parts.map((part) =>
    part.match ? (
      <strong key={part.at} className="font-medium text-text">
        {part.text}
      </strong>
    ) : (
      <span key={part.at}>{part.text}</span>
    ),
  )
}
