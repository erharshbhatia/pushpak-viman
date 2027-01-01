import { LinkSimpleIcon } from "@phosphor-icons/react"
import { useEffect } from "react"
import { useLocation } from "react-router-dom"

import { useEditorCatalog, useFilters, useGraphSchema } from "@/entities/flow"
import { helpHref, type HelpEntry, type HelpTopic } from "@/features/help"
import { EntryBody, FieldRequirement, RichText } from "@/features/help/guide"
import { cn } from "@/shared/lib/cn"

import { sectionsOf } from "../model/sections"
import { GuideHeader } from "./GuideHeader"

/**
 * One topic: its headings on a white surface, each field of a heading
 * in a list under it. A deep link (`#anchor`) scrolls to its entry and marks it.
 */
export function TopicView({ topic, anchor }: { topic: HelpTopic; anchor: string }) {
  const { key } = useLocation()
  // The live blocks (schema metadata, edge and function tables) grow when the catalog
  // arrives, pushing the target down: scroll again once they have loaded.
  const loaded = [useEditorCatalog().status, useGraphSchema().status, useFilters().status].join()

  return (
    <article className="flex flex-col gap-6" data-testid="help-topic" data-topic={topic.id}>
      <ScrollToAnchor key={`${topic.id}#${anchor}|${key}|${loaded}`} anchor={anchor} />
      <GuideHeader trail={topic.group} title={topic.title}>
        <RichText text={topic.summary} />
      </GuideHeader>
      <div className="flex max-w-[760px] flex-col gap-8 rounded-lg border border-border bg-surface px-5 py-7 md:px-9 md:py-8">
        {sectionsOf(topic).map(({ entry, fields }) => (
          <section
            key={entry.anchor}
            id={entry.anchor}
            data-testid={entry.anchor === anchor ? "help-target" : undefined}
            data-targeted={entry.anchor === anchor ? "" : undefined}
            className={cn(
              "flex scroll-mt-6 flex-col gap-3",
              entry.anchor === anchor && "-mx-4 rounded-md bg-primary-subtle px-4 py-3",
            )}
          >
            <EntryHeading topic={topic} entry={entry} />
            <EntryBody entry={entry} />
            {fields.length > 0 ? (
              <div className="flex flex-col overflow-hidden rounded-md border border-border">
                {fields.map((field) => (
                  <FieldRow key={field.anchor} topic={topic} field={field} anchor={anchor} />
                ))}
              </div>
            ) : null}
          </section>
        ))}
      </div>
    </article>
  )
}

function EntryHeading({ topic, entry }: { topic: HelpTopic; entry: HelpEntry }) {
  return (
    <h2 className="group/heading flex items-center gap-2 text-md leading-md font-semibold text-text">
      {entry.title}
      <AnchorLink topic={topic} entry={entry} />
    </h2>
  )
}

/** A field under a heading: its name, whether it is required, and its text. */
function FieldRow({
  topic,
  field,
  anchor,
}: {
  topic: HelpTopic
  field: HelpEntry
  anchor: string
}) {
  const targeted = field.anchor === anchor

  return (
    <section
      id={field.anchor}
      data-testid={targeted ? "help-target" : undefined}
      data-targeted={targeted ? "" : undefined}
      className={cn(
        "group/heading flex scroll-mt-6 flex-col gap-1.5 border-border py-3.5 pr-4 not-last:border-b",
        targeted ? "border-l-2 border-l-primary bg-primary-subtle pl-3.5" : "pl-4",
      )}
    >
      <h3 className="flex items-center gap-2">
        <span
          className={cn(
            "text-sm leading-[20px] font-medium text-text",
            field.schema ? "font-mono" : "font-sans",
          )}
        >
          {field.title}
        </span>
        {field.schema ? <FieldRequirement field={field.schema} /> : null}
        <AnchorLink topic={topic} entry={field} className="ml-auto" />
      </h3>
      <EntryBody entry={field} />
    </section>
  )
}

/** "Link to …": shown on hover or focus, and always on the entry a link landed on. */
function AnchorLink({
  topic,
  entry,
  className,
}: {
  topic: HelpTopic
  entry: HelpEntry
  className?: string
}) {
  return (
    <a
      href={helpHref({ topic: topic.id, anchor: entry.anchor })}
      aria-label={`Link to ${entry.title}`}
      className={cn(
        "inline-flex size-6 shrink-0 items-center justify-center rounded-sm text-text-tertiary opacity-0 outline-none group-hover/heading:opacity-100 hover:bg-subtle hover:text-primary focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-blue-100 [[data-targeted]_&]:text-primary [[data-targeted]_&]:opacity-100",
        className,
      )}
    >
      <LinkSimpleIcon aria-hidden="true" className="size-4" />
    </a>
  )
}

/**
 * Scrolls to the entry `anchor` names, or to the top, when it mounts. TopicView keys it by
 * the topic, the link followed and the catalogs loaded, so each of those scrolls again.
 */
function ScrollToAnchor({ anchor }: { anchor: string }) {
  useEffect(() => {
    const target = anchor ? document.getElementById(anchor) : null

    if (target) target.scrollIntoView({ block: "start" })
    else window.scrollTo({ top: 0 })
  }, [anchor])

  return null
}
