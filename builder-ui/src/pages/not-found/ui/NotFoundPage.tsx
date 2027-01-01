import { CompassIcon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"

import { routes } from "@/shared/config/routes"
import { buttonVariants } from "@/shared/ui/button"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/shared/ui/empty"

/** What an unknown address shows inside the console frame, with a way back to the workflows. */
export function NotFoundPage() {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <CompassIcon aria-hidden="true" />
        </EmptyMedia>
        <EmptyTitle>Page not found</EmptyTitle>
        <EmptyDescription>
          There&apos;s nothing at this address. Check the link, or go back to your workflows.
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        {/* A link styled as a button, as on the Workflows page: Base UI's Button would give the
            link role="button". */}
        <Link to={routes.library()} className={buttonVariants()}>
          Back to Workflows
        </Link>
      </EmptyContent>
    </Empty>
  )
}
