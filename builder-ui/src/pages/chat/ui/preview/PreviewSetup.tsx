/**
 * Before a test chat exists: who the customer is — a described
 * person, never a fixture id or a user key (`customers.ts`), the ones made for this workflow
 * first, "Show all customers" for the rest — the channel, and how the customer opens (one of the
 * workflow's example phrases) for a root target; the typed `inputs` and an optional "via caller"
 * for a subgraph target; and the open test chats to continue. `autostart` (the "Chat" entry
 * points) starts at once with the defaults: the first customer made for this workflow, unless a
 * subgraph needs inputs the author has to type first.
 */
import { Link } from "react-router-dom"

import { graphTitleFor as graphTitle } from "@/entities/flow"
import { withStoredFixtures } from "@/entities/scenario"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import type {
  GraphOverview,
  PreviewCreate,
  PreviewOptions,
  PreviewStarted,
} from "@/shared/api/builder/dto"
import { useFixtures } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { ErrorAlert } from "@/shared/ui/error-details"

import type { PreviewChatTarget } from "../../model/preview-target"
import { useSetupSubject } from "../../model/use-setup-subject"
import { card, link, note } from "../chat-look"
import { OpenPreviews } from "./OpenPreviews"
import { SetupForm, type SetupDefaults } from "./SetupForm"
import { TestChatHistory } from "./TestChatHistory"

/** A test chat before it starts: the setup form, the open test chats and the past ones. */
export function PreviewSetup({
  target,
  graphs,
  options: suppliedOptions,
  autostart,
  defaults,
  onStarted,
  onResume,
}: {
  target: PreviewChatTarget
  graphs: readonly GraphOverview[]
  options: PreviewOptions
  autostart: boolean
  defaults?: SetupDefaults
  onStarted: (started: PreviewStarted, request: PreviewCreate) => void
  onResume: (previewId: string, target: PreviewChatTarget) => void
}) {
  const subject = useSetupSubject(target)
  const stored = useFixtures()
  const options = withStoredFixtures(suppliedOptions, stored.data ?? [])
  const title = graphTitle(graphs, target.graphId)

  return (
    <section
      className={cn(card, "w-full overflow-hidden")}
      data-testid="preview-setup"
      aria-label="Start a test chat"
    >
      <header className="flex flex-col gap-1.5 border-b border-border px-6 pt-4.5 pb-4">
        <h2 className="flex items-center gap-2 text-md leading-md font-semibold text-text">
          Test chat: ‘{title}’{target.kind === "version" ? ` (version ${target.version})` : ""}
          <HelpLink
            to={helpRef.topic({ topic: TOPICS.tasks, anchor: "try" })}
            label="trying a workflow"
            testId="help-try"
          />
        </h2>
        <p className="text-sm leading-sm text-text-secondary">
          Try your saved workflow as a customer. Starting a test chat does not publish or activate
          the workflow.
        </p>
      </header>
      <div className="flex flex-col gap-4.5 px-6 pt-5 pb-6">
        {!options.model_configured && (
          <output className={note.warning}>
            Test chats are not available right now: the AI service is not set up on this server. Ask
            your administrator.
          </output>
        )}
        <OpenPreviews target={target} graphs={graphs} options={options} onResume={onResume} />
        <TestChatHistory graphs={graphs} />
        {subject.state === "loading" && (
          <p className="text-sm leading-sm text-text-secondary">Loading the {target.kind}…</p>
        )}
        {subject.state === "error" && (
          <ErrorAlert error={subject.error} title={`Could not load the ${target.kind}`} />
        )}
        {subject.state === "no-draft" && (
          <p className={note.warning} role="alert" data-testid="preview-no-draft">
            {target.graphId} has no draft to preview.{" "}
            <Link to={routes.draft(target.graphId)} className={link}>
              Start one
            </Link>
            , or chat with a stored version.
          </p>
        )}
        {subject.state === "ready" && (
          <SetupForm
            key={`${subject.kind}:${subject.revision ?? ""}`}
            target={target}
            subject={subject}
            graphs={graphs}
            options={options}
            autostart={autostart}
            defaults={defaults}
            onStarted={onStarted}
          />
        )}
      </div>
    </section>
  )
}
