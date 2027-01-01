import { MagnifyingGlassIcon } from "@phosphor-icons/react"
import { useEffect, useRef } from "react"
import { Link } from "react-router-dom"

import { helpHref, type HelpTopic } from "@/features/help"
import { topicsByGroup } from "@/features/help/guide"
import { cn } from "@/shared/lib/cn"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/shared/ui/input-group"

import { headingOf } from "../model/sections"

/**
 * Guide: the column beside the page. Search on top, then every topic by group; the
 * open topic lists its headings, the one in view marked. Below 1024px only search shows.
 */
export function GuideContents({
  topic,
  anchor,
  query,
  onQueryChange,
}: {
  topic: HelpTopic | undefined
  anchor: string
  query: string
  onQueryChange: (query: string) => void
}) {
  const heading = topic && anchor ? headingOf(topic, anchor) : undefined

  return (
    <aside
      aria-label="Guide contents"
      className="flex shrink-0 flex-col gap-5 border-b border-border px-5 py-4 md:px-10 lg:sticky lg:top-0 lg:h-svh lg:w-[272px] lg:overflow-y-auto lg:border-r lg:border-b-0 lg:py-8 lg:pr-4 lg:pl-8"
    >
      <InputGroup className="shrink-0 bg-surface">
        <InputGroupAddon>
          <MagnifyingGlassIcon />
        </InputGroupAddon>
        <InputGroupInput
          type="search"
          aria-label="Search the guide"
          placeholder="Search the guide"
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
        />
      </InputGroup>
      <nav aria-label="Guide topics" className="hidden flex-col gap-5 lg:flex">
        {topicsByGroup().map(({ group, topics }) => (
          <div key={group} className="flex flex-col gap-px">
            <div className="px-2.5 pb-1.5 text-xs leading-xs font-medium text-text-tertiary">
              {group}
            </div>
            {topics.map((item) => {
              const open = item.id === topic?.id

              return (
                <div key={item.id} className="flex flex-col">
                  <Link
                    to={helpHref({ topic: item.id })}
                    aria-current={open ? "page" : undefined}
                    className={cn(
                      "rounded-sm px-2.5 py-1.5 text-sm leading-[18px] outline-none focus-visible:ring-2 focus-visible:ring-blue-100",
                      open
                        ? "bg-primary-subtle font-medium text-primary-hover"
                        : "text-gray-700 hover:bg-subtle hover:text-text",
                    )}
                  >
                    {item.title}
                  </Link>
                  {open ? <TopicHeadings topic={item} current={heading} /> : null}
                </div>
              )
            })}
          </div>
        ))}
      </nav>
    </aside>
  )
}

/**
 * The open topic's headings, on a rail; the one the link landed in gets the accent. Each topic
 * mounts its own, which brings it into view in the contents column (it scrolls on its own).
 */
function TopicHeadings({ topic, current }: { topic: HelpTopic; current: string | undefined }) {
  const list = useRef<HTMLUListElement>(null)
  const headings = topic.entries.filter((entry) => entry.level === 2)

  useEffect(() => {
    const aside = list.current?.closest("aside")
    const open = list.current?.previousElementSibling

    if (!aside || !open) return

    const top =
      open.getBoundingClientRect().top - aside.getBoundingClientRect().top + aside.scrollTop
    const fits = top >= aside.scrollTop && top + 160 <= aside.scrollTop + aside.clientHeight

    if (!fits) aside.scrollTop = Math.max(0, top - aside.clientHeight / 3)
  }, [])

  if (headings.length === 0) return null

  return (
    <ul ref={list} className="flex flex-col py-1 pl-2.5">
      {headings.map((entry) => {
        const here = entry.anchor === current

        return (
          <li key={entry.anchor} className="flex">
            <Link
              to={helpHref({ topic: topic.id, anchor: entry.anchor })}
              className={cn(
                "w-full border-l py-[5px] text-sm leading-[18px] outline-none focus-visible:ring-2 focus-visible:ring-blue-100",
                here
                  ? "border-l-2 border-primary pl-[11px] font-medium text-text"
                  : "border-border pl-3 text-text-secondary hover:text-text",
              )}
            >
              {entry.title}
            </Link>
          </li>
        )
      })}
    </ul>
  )
}
