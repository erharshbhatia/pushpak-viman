import { Link } from "react-router-dom"

import { helpHref } from "@/features/help"
import { RichText, topicsByGroup } from "@/features/help/guide"

import { GuideHeader } from "./GuideHeader"

/** Guide · index: every topic by group, its name and what it covers. */
export function GuideIndex() {
  return (
    <div className="flex flex-col gap-6" data-testid="help-index">
      <GuideHeader title="Guide">
        What each part of a workflow means and how to set it up. Every ? in the console opens the
        matching entry here.
      </GuideHeader>
      <div className="flex max-w-[760px] flex-col gap-7 rounded-lg border border-border bg-surface px-5 py-7 md:px-9">
        {topicsByGroup().map(({ group, topics }) => (
          <section key={group} className="flex flex-col">
            <h2 className="pb-2.5 text-md leading-md font-semibold text-text">{group}</h2>
            <ul className="flex flex-col">
              {topics.map((topic) => (
                <li
                  key={topic.id}
                  className="flex flex-col gap-1 border-t border-border py-2.5 md:flex-row md:gap-5"
                >
                  <Link
                    to={helpHref({ topic: topic.id })}
                    className="shrink-0 text-base leading-sm font-medium text-primary hover:underline md:w-[220px]"
                  >
                    {topic.title}
                  </Link>
                  <span className="min-w-0 flex-1 text-sm leading-sm text-text-secondary">
                    <RichText text={topic.summary} />
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  )
}
