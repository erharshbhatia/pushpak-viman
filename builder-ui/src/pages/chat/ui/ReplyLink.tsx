/** In the trace of a stored or live chat: the exact version a reply came from. */
import type { ReactNode } from "react"
import { Link } from "react-router-dom"

import { refGraphId } from "@/entities/flow"
import { routes } from "@/shared/config/routes"

import type { TraceRow } from "../model/conversation-trace"
import { link } from "./chat-look"

const REF_VERSION = /@(\d+)$/

/** A trace row's link to the version that wrote the reply, or nothing when no workflow did. */
export function replyLink(row: TraceRow): ReactNode {
  const version = REF_VERSION.exec(row.targetRef ?? "")?.[1]

  if (!row.targetRef || !version) return null

  return (
    <Link
      to={routes.version(refGraphId(row.targetRef), Number(version))}
      className={link}
      data-testid="trace-graph-link"
      title={row.targetRef}
    >
      Open version {version}
    </Link>
  )
}
