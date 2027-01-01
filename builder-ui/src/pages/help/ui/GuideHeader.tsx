import type { ReactNode } from "react"
import { Link } from "react-router-dom"

import { PageDescription, PageHeading, PageTitle } from "@/shared/ui/page-header"

/** The guide's page header: where this sits in the guide, the title and one line under it. */
export function GuideHeader({
  trail,
  title,
  children,
}: {
  /** The group the topic sits in; the guide's own pages have none. */
  trail?: string
  title: ReactNode
  children: ReactNode
}) {
  return (
    <PageHeading className="max-w-[760px] gap-1.5">
      {trail ? (
        <nav
          aria-label="Breadcrumbs"
          className="flex items-center gap-1.5 text-sm leading-[18px] text-text-tertiary"
        >
          <Link to="/help" className="hover:text-text">
            Guide
          </Link>
          <span aria-hidden="true" className="text-gray-300">
            /
          </span>
          <span>{trail}</span>
        </nav>
      ) : null}
      <PageTitle className="leading-[36px]">{title}</PageTitle>
      <PageDescription className="text-md leading-md">{children}</PageDescription>
    </PageHeading>
  )
}
