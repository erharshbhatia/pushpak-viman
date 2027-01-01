/**
 * The Guide (`/help`, `/help/:topic#anchor`), in the console frame: the contents column with search, and the index, a topic, or search
 * results beside it. Deep links land on their entry (scrolled to and marked). Loaded lazily
 * with the guide content.
 */
import { QuestionIcon } from "@phosphor-icons/react"
import { Link, useLocation, useParams, useSearchParams } from "react-router-dom"

import { findTopic } from "@/features/help/guide"
import { cn } from "@/shared/lib/cn"
import { buttonVariants } from "@/shared/ui/button"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/shared/ui/empty"

import { GuideContents } from "./GuideContents"
import { GuideIndex } from "./GuideIndex"
import { SearchResults } from "./SearchResults"
import { TopicView } from "./TopicView"

export function HelpPage() {
  const { topic: topicId } = useParams()
  const { hash } = useLocation()
  const [params, setParams] = useSearchParams()
  const query = params.get("q") ?? ""
  const topic = topicId ? findTopic(topicId) : undefined
  const anchor = decodeHash(hash)

  return (
    <div className="flex flex-1 flex-col lg:flex-row">
      <GuideContents
        topic={topic}
        anchor={anchor}
        query={query}
        onQueryChange={(next) => setParams(next ? { q: next } : {}, { replace: true })}
      />
      <section
        aria-label="Guide topic"
        className="flex min-w-0 flex-1 flex-col gap-6 px-5 py-7 md:px-10 lg:py-8"
      >
        <GuideMain query={query} topicId={topicId} topic={topic} anchor={anchor} />
      </section>
    </div>
  )
}

/** What the page shows: search results while searching, else the topic, else the index. */
function GuideMain({
  query,
  topicId,
  topic,
  anchor,
}: {
  query: string
  topicId: string | undefined
  topic: ReturnType<typeof findTopic>
  anchor: string
}) {
  if (query.trim()) return <SearchResults query={query} />

  if (!topicId) return <GuideIndex />

  if (!topic) return <MissingTopic topicId={topicId} />

  return <TopicView topic={topic} anchor={anchor} />
}

/** A link to a topic the guide doesn't have (an old or mistyped link). */
function MissingTopic({ topicId }: { topicId: string }) {
  return (
    <div
      className="flex max-w-[760px] rounded-lg border border-border bg-surface"
      data-testid="help-missing"
    >
      <Empty className="py-10">
        <EmptyHeader className="gap-1.5">
          <EmptyMedia variant="icon">
            <QuestionIcon />
          </EmptyMedia>
          <EmptyTitle className="pt-1.5 text-md leading-md">No such topic</EmptyTitle>
          <EmptyDescription>
            There is no guide topic <code className="font-mono text-text">{topicId}</code>. The link
            may be old.
          </EmptyDescription>
        </EmptyHeader>
        <EmptyContent>
          <Link to="/help" className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
            Back to the guide
          </Link>
        </EmptyContent>
      </Empty>
    </div>
  )
}

/** The anchor of a location hash; a malformed escape is kept as written. */
function decodeHash(hash: string): string {
  const raw = hash.replace(/^#/, "")

  try {
    return decodeURIComponent(raw)
  } catch {
    return raw
  }
}
