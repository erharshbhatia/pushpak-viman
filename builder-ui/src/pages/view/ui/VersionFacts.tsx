/**
 * The side panel with no step selected: when and by whom the version was published (and
 * retired), its ref, checksum and number of tests, the test chat, its tests (and a link to
 * read them), the subgraphs it
 * pins (linked to their versions), every non-node section, and the YAML export.
 */
import { Link } from "react-router-dom"

import { subgraphUses } from "@/entities/flow"
import { VersionTests } from "@/features/check-run"
import { ExportVersion } from "@/features/export-version"
import type { GraphVersion } from "@/shared/api/builder/dto"
import { ORCHESTRATOR } from "@/shared/config/chat-target"
import { previewChatPath, routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { textKeys } from "@/shared/lib/text-keys"
import { buttonVariants } from "@/shared/ui/button"

import { formatTime } from "../model/format"
import { SectionsList } from "./SectionsList"

const sectionTitle = "text-sm leading-sm font-semibold text-text"

export function VersionFacts({
  version: v,
  active,
}: {
  version: GraphVersion
  /** The workflow's live version (null: none); undefined until the list loads. */
  active: number | null | undefined
}) {
  const uses = subgraphUses(v.spec)

  return (
    <div data-testid="version-facts" className="flex flex-col divide-y divide-border">
      <section className="flex flex-col gap-2 px-5 pt-4.5 pb-4">
        <h2 className="text-xs leading-xs font-medium tracking-[0.04em] text-text-tertiary uppercase">
          This version
        </h2>
        <p className="text-sm leading-sm text-gray-700">
          Published {formatTime(v.published_at)} by {v.published_by}
          {v.retired_at ? ` · retired ${formatTime(v.retired_at)} by ${v.retired_by ?? "?"}` : ""}
        </p>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 rounded-md border border-border bg-gray-25 px-3 py-2.5 text-xs leading-[18px]">
          <dt className="text-text-tertiary">Ref</dt>
          <dd
            className="truncate text-right font-mono text-text"
            title={`${v.graph_id}@${v.version}`}
          >
            {v.graph_id}@{v.version}
          </dd>
          <dt className="text-text-tertiary">Kind · status</dt>
          <dd className="text-right font-mono text-text">
            {v.kind} · {v.status}
          </dd>
          <dt className="text-text-tertiary">Checksum</dt>
          <dd className="text-right">
            <code className="font-mono text-text" title={v.checksum}>
              {v.checksum.slice(0, 12)}
            </code>
          </dd>
          <dt className="text-text-tertiary">Tests</dt>
          <dd className="text-right text-text">
            {v.scenarios.length} test{v.scenarios.length === 1 ? "" : "s"}
          </dd>
        </dl>
      </section>

      {active !== undefined ? <TryIt version={v} active={active} /> : null}

      <section className="flex flex-col gap-3 px-5 py-4">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className={sectionTitle}>Tests</h2>
          <Link
            to={routes.versionTests(v.graph_id, v.version)}
            className="text-sm leading-sm font-medium text-primary hover:underline"
            data-testid="version-see-tests"
          >
            See the tests
          </Link>
        </div>
        <VersionTests version={v} label="Run tests" />
        <p className="rounded-md bg-primary-subtle px-2.5 py-2 text-xs leading-xs text-gray-700">
          Select a step to read what it does.
        </p>
      </section>

      {uses.length > 0 ? (
        <section className="flex flex-col gap-1.5 px-5 py-4">
          <h2 className={sectionTitle}>Reusable parts it uses</h2>
          <ul data-testid="subgraph-uses" className="flex flex-col gap-1">
            {textKeys(uses, (u) => u.nodeId).map(([key, u]) => (
              <li
                key={key}
                className="flex items-baseline justify-between gap-3 font-mono text-xs leading-[18px]"
              >
                <code className="min-w-0 truncate text-text-secondary">{u.nodeId}</code>
                <Link
                  to={routes.version(u.graphId, u.version)}
                  className="shrink-0 text-primary hover:underline"
                >
                  <code>{u.ref}</code>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <SectionsList spec={v.spec} />

      <section className="flex flex-col gap-2 px-5 py-4">
        <h2 className={sectionTitle}>Export</h2>
        <ExportVersion graphId={v.graph_id} versions={[v.version]} />
      </section>
    </div>
  )
}

/**
 * The test chat on this version and, for the live version of a workflow customers start,
 * a chat as a customer would have today (as the builder's chat button did).
 */
function TryIt({ version: v, active }: { version: GraphVersion; active: number | null }) {
  const retired = v.status === "RETIRED"
  const isActive = v.kind === "ROOT" && v.version === active
  const note = retired
    ? "Retired: the test chat runs a copy on test systems; the version stays retired."
    : "A test chat on test systems: nothing reaches real customers or real systems."

  return (
    <section className="flex flex-col gap-2 px-5 py-4" data-testid="chat-with">
      <h2 className={sectionTitle}>Try it</h2>
      <div className="flex flex-wrap gap-2">
        <Link
          to={previewChatPath({ kind: "version", graphId: v.graph_id, version: v.version })}
          title={note}
          className={cn(buttonVariants({ size: "sm" }))}
        >
          Try this version in a test chat
        </Link>
        {isActive ? (
          <Link
            to={routes.chat(ORCHESTRATOR)}
            title="Chat as a customer would today: only live workflows answer, on the real systems."
            className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
          >
            Chat as a customer would today
          </Link>
        ) : null}
      </div>
      <p className="text-xs leading-xs text-text-tertiary">{note}</p>
    </section>
  )
}
