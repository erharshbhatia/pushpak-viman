/**
 * The full-height frame of a live web chat and of a saved one: a header with the way back and the
 * chat's actions, the messages, and the trace beside them when it is open.
 */
import { ArrowLeftIcon } from "@phosphor-icons/react"
import type { ReactNode, Ref } from "react"
import { Link } from "react-router-dom"

import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { buttonVariants } from "@/shared/ui/button"

export function ChatScreen({
  title,
  facts,
  actions,
  notice,
  footer,
  trace,
  scroller,
  children,
}: {
  title: string
  /** One line under the title. */
  facts: ReactNode
  actions?: ReactNode
  /** Between the header and the messages. */
  notice?: ReactNode
  footer?: ReactNode
  /** The trace, when it is open. */
  trace?: ReactNode
  /** The element the messages scroll in. */
  scroller?: Ref<HTMLDivElement>
  children: ReactNode
}) {
  return (
    <div className="flex h-dvh min-h-0 flex-col bg-canvas" data-testid="web-chat">
      <header className="flex min-h-16 shrink-0 flex-wrap items-center gap-2.5 border-b border-border bg-surface px-4 py-2">
        <Link
          to={routes.liveChats()}
          aria-label="Back to Live web chat"
          title="Back to Live web chat"
          className={buttonVariants({ variant: "ghost", size: "icon-sm" })}
        >
          <ArrowLeftIcon aria-hidden="true" />
        </Link>
        <div className="min-w-[160px] flex-1">
          <h1 className="truncate text-md leading-md font-semibold text-text">{title}</h1>
          <p className="truncate text-xs leading-xs text-text-tertiary">{facts}</p>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </header>
      {notice}
      <div className="flex min-h-0 flex-1">
        <section aria-label="Chat" className="flex min-w-0 flex-1 flex-col">
          <div ref={scroller} className="flex min-h-0 flex-1 flex-col overflow-y-auto">
            {children}
          </div>
          {footer}
        </section>
        {trace && (
          <div
            className={cn("w-[380px] shrink-0 overflow-y-auto border-l border-border p-3")}
            data-testid="web-chat-trace"
          >
            {trace}
          </div>
        )}
      </div>
    </div>
  )
}
