/**
 * "For developers: how messages are routed": one entry per request of each live workflow (the
 * engine's catalog), the version that answers it, whether it is offered on the channel, and
 * whether it has a menu entry.
 */
import { CaretRightIcon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"

import { channelLabel } from "@/entities/flow"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"

import type { LiveModel } from "../model/derive"
import { bodyRow, card, headRow } from "./look"

export function RoutingTable({ model, channel }: { model: LiveModel; channel: string }) {
  return (
    <details className={cn("group", card)} data-testid="live-developers">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-3.5 text-sm leading-sm font-medium text-text-secondary hover:text-text [&::-webkit-details-marker]:hidden">
        <CaretRightIcon
          aria-hidden="true"
          className="size-3 text-text-tertiary transition-transform duration-120 ease-out group-open:rotate-90"
        />
        For developers: how messages are routed
      </summary>
      <p className="px-5 pb-3 text-sm leading-sm text-text-tertiary">
        One entry per request of each live workflow. A workflow is offered where it allows (or
        everywhere when it names no place).
      </p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-left" data-testid="live-routes">
          <thead>
            <tr className={headRow}>
              <th scope="col" className="px-5 font-medium">
                Request
              </th>
              <th scope="col" className="w-[280px] px-3 font-medium">
                Answered by
              </th>
              <th scope="col" className="w-[170px] px-3 font-medium">
                On {channelLabel(channel)}
              </th>
              <th scope="col" className="w-[110px] px-5 font-medium">
                Menu entry
              </th>
            </tr>
          </thead>
          <tbody className="text-sm leading-sm">
            {model.routes.length === 0 ? (
              <tr>
                <td colSpan={4} className="px-5 py-3.5 text-text-tertiary">
                  Nothing is offered: no workflow is live.
                </td>
              </tr>
            ) : null}
            {model.routes.map((r) => (
              <tr key={r.intent} data-testid={`live-route-${r.intent}`} className={bodyRow}>
                <td className="px-5 py-3">
                  <span className="text-gray-700">{r.description}</span>{" "}
                  <code className="block font-mono text-xs leading-xs text-text-tertiary">
                    {r.intent}
                  </code>
                </td>
                <td className="px-3 py-3">
                  <Link
                    to={routes.version(r.graphId, r.version)}
                    className="text-primary hover:underline"
                  >
                    {r.title} <span className="text-text-tertiary">version {r.version}</span>
                  </Link>{" "}
                  <code className="block font-mono text-xs leading-xs text-text-tertiary">
                    {r.graphId}@{r.version}
                  </code>
                </td>
                <td className="px-3 py-3">
                  {r.eligible ? (
                    "yes"
                  ) : (
                    <span className="text-text-tertiary">
                      no (only {r.channels.map(channelLabel).join(", ")})
                    </span>
                  )}
                </td>
                <td className="px-5 py-3">
                  {r.buttons.length > 0 ? "yes" : <span className="text-text-tertiary">no</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}
