/**
 * The main menu on a channel as customers see it: each choice's label, as a chat button, and the
 * request and version it starts.
 */
import { ArrowRightIcon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"

import { channelLabel } from "@/entities/flow"
import { routes } from "@/shared/config/routes"

import type { LiveModel, MenuView } from "../model/derive"
import { card, cardTitle } from "./look"

const NOTE = {
  buttons:
    "What a customer sees when they ask for the menu: each entry shows its menu label, or the workflow’s name when it has none.",
  all: "No live workflow asked for a menu entry, so the menu lists every live one.",
  empty: "Nothing is live here, so the menu says there is nothing to offer.",
} satisfies Record<MenuView["mode"], string>

export function MenuCard({ model, channel }: { model: LiveModel; channel: string }) {
  const { menu } = model

  return (
    <section aria-label="The main menu" className={card}>
      <header className="flex flex-col gap-1 border-b border-border px-5 pt-4 pb-3.5">
        <h2 className={cardTitle}>The main menu on {channelLabel(channel)}</h2>
        <p className="text-sm leading-sm text-text-tertiary">{NOTE[menu.mode]}</p>
      </header>
      <ol className="flex flex-col py-2" data-testid="live-menu">
        {menu.entries.map((e, i) => (
          <li key={e.intent} className="flex items-center gap-3 px-5 py-2">
            <span className="w-4.5 shrink-0 font-mono text-xs leading-[18px] text-text-tertiary">
              {i + 1}
            </span>
            <span className="flex w-[200px] shrink-0">
              <span className="inline-flex h-7.5 items-center rounded-full border border-primary-border bg-primary-subtle px-3.5 text-sm leading-[18px] font-medium text-primary-hover">
                {e.label}
              </span>
            </span>
            <ArrowRightIcon aria-hidden="true" className="size-3.5 shrink-0 text-text-tertiary" />
            <Link
              to={routes.version(e.graphId, e.version)}
              className="min-w-0 flex-1 text-sm leading-sm text-primary hover:underline"
            >
              {e.description || e.title}{" "}
              <span className="text-text-tertiary">(version {e.version})</span>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  )
}
