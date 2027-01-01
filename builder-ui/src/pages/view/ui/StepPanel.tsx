/**
 * The side panel with a step selected, the page's only read-out of it (the canvas opens no
 * drawer here): kind, name, "What it does", settings (quoted text, answers as chips), "What
 * happens next" with the canvas's tags (failure, loop, not drawn), "Reached from", "More
 * options". Plain words only; ids, formulas and the stored node sit under a collapsed "Show
 * technical details". The steps listed open on the canvas. Nothing here edits.
 */
import { ArrowLeftIcon, CaretRightIcon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"

import { NO_VOCABULARY } from "@/entities/flow"
import { type ExitInfo, type StepFacts, useFlowVocabulary } from "@/features/flow-canvas"
import { routes } from "@/shared/config/routes"
import type { JsonObject } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"

import { stepReadOut, type ReadOutLink } from "../model/readOut"

const sectionTitle = "text-sm leading-sm font-semibold text-text"
/** A setting's value; a long formula wraps inside it (a pill while it fits on one line). */
const chip =
  "inline-flex min-h-[22px] max-w-full items-center rounded-[11px] bg-subtle px-2 py-[3px] text-xs leading-xs text-gray-700 [overflow-wrap:anywhere]"
const summaryRow =
  "flex cursor-pointer list-none items-center gap-1.5 text-sm leading-sm text-text-secondary select-none hover:text-text [&::-webkit-details-marker]:hidden"

export function StepPanel({
  nodeId,
  spec,
  back,
  onBack,
  onFocus,
  facts,
}: {
  nodeId: string
  spec: JsonObject
  /** The version's name on the back link ("region_finder@1"). */
  back: string
  onBack: () => void
  /** Bring another step into view (the steps this one leads to or comes from). */
  onFocus: (nodeId: string) => void
  /** The flow canvas's facts on the ways out (loops, failures); null on the old canvas. */
  facts: StepFacts | null
}) {
  const vocabulary = useFlowVocabulary()
  const out = stepReadOut({
    spec,
    stepId: nodeId,
    vocabulary: vocabulary.status === "ready" ? vocabulary.vocabulary : NO_VOCABULARY,
  })

  return (
    <div className="flex flex-col">
      <button
        type="button"
        onClick={onBack}
        className="flex items-center gap-1.5 border-b border-border px-5 py-3 text-left font-mono text-xs leading-[18px] text-text-secondary hover:bg-gray-25 hover:text-text"
      >
        <ArrowLeftIcon aria-hidden="true" className="size-3.5" />
        {back}
      </button>
      {out ? (
        <div
          data-testid="node-panel"
          data-node-id={nodeId}
          className="flex flex-col divide-y divide-border"
        >
          <section className="flex flex-col gap-1 px-5 py-4">
            <p
              className="text-xs leading-xs font-medium text-text-tertiary"
              data-testid="node-kind"
            >
              {out.kind}
              {facts?.spine.includes(nodeId) ? " · on the main path" : ""}
              {facts?.endings.has(nodeId) ? " · ending" : ""}
            </p>
            <h2 className="text-md leading-md font-semibold text-text">{out.name}</h2>
          </section>

          <section className="flex flex-col gap-1.5 px-5 py-4">
            <h3 className={sectionTitle}>What it does</h3>
            <p className="text-sm leading-sm text-gray-700" data-testid="node-summary">
              {out.summary}
            </p>
            {textKeys(out.notes, (n) => n).map(([key, n]) => (
              <p key={key} className="text-sm leading-sm text-text-tertiary">
                {n}
              </p>
            ))}
          </section>

          {out.settings.length > 0 ? (
            <section className="flex flex-col gap-2 px-5 py-4">
              <h3 className={sectionTitle}>Settings</h3>
              <dl className="flex flex-col gap-1.5" data-testid="node-settings">
                {textKeys(out.settings, (s) => s.label).map(([key, s]) => (
                  <div key={key} className="flex gap-3 text-sm leading-sm" data-testid="setting">
                    <dt className="w-[120px] shrink-0 text-text-tertiary">{s.label}</dt>
                    <dd className="flex min-w-0 flex-col gap-1.5 text-text">
                      {s.text ? (
                        <span
                          className={
                            s.quote
                              ? "rounded-r-md border-l-2 border-border-strong bg-gray-25 px-2.5 py-1.5"
                              : undefined
                          }
                        >
                          {s.text}
                        </span>
                      ) : null}
                      {s.chips && s.chips.length > 0 ? (
                        <span className="flex flex-wrap gap-1">
                          {textKeys(s.chips, (c) => c).map(([chipKey, c]) => (
                            <span key={chipKey} className={chip} data-testid="setting-chip">
                              {c}
                            </span>
                          ))}
                        </span>
                      ) : null}
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          ) : null}

          {out.reusableFlow ? (
            <p data-testid="subgraph-link" className="px-5 py-4 text-sm leading-sm text-gray-700">
              Ready-made flow:{" "}
              <Link
                to={routes.version(out.reusableFlow.graphId, out.reusableFlow.version)}
                className="font-medium text-primary hover:underline"
              >
                {out.reusableFlow.title}
              </Link>
            </p>
          ) : null}

          <section className="flex flex-col gap-1.5 px-5 py-4">
            <h3 className={sectionTitle}>What happens next</h3>
            {out.next.length === 0 ? (
              <p className="text-sm leading-sm text-text-tertiary">
                Nowhere: the conversation ends here.
              </p>
            ) : (
              <StepLinks
                links={out.next}
                testId="next"
                onFocus={onFocus}
                exits={facts?.exits.get(nodeId) ?? null}
              />
            )}
          </section>

          {out.reachedFrom.length > 0 ? (
            <section className="flex flex-col gap-1.5 px-5 py-4">
              <h3 className={sectionTitle}>Reached from</h3>
              <StepLinks
                links={out.reachedFrom}
                testId="reached-from"
                onFocus={onFocus}
                exits={null}
              />
            </section>
          ) : null}

          <details data-testid="more-options" className="group/more px-5 py-3.5">
            <summary className={summaryRow}>
              <CaretRightIcon
                aria-hidden="true"
                className="size-3 transition-transform duration-120 ease-out group-open/more:rotate-90"
              />
              More options
            </summary>
            <details data-testid="technical-details" className="group/tech mt-2.5 pl-4">
              <summary className={summaryRow}>
                <CaretRightIcon
                  aria-hidden="true"
                  className="size-3 transition-transform duration-120 ease-out group-open/tech:rotate-90"
                />
                Show technical details
              </summary>
              <div className="mt-2 flex flex-col gap-2 text-xs leading-xs text-text-secondary">
                <p>
                  <code className="font-mono">{out.technical.id}</code> ·{" "}
                  <code className="font-mono">{out.technical.type}</code>
                </p>
                {out.technical.exits.length > 0 ? (
                  <ul className="flex flex-col gap-0.5">
                    {textKeys(out.technical.exits, (e) => e).map(([key, e]) => (
                      <li key={key}>
                        <code className="font-mono">{e}</code>
                      </li>
                    ))}
                  </ul>
                ) : null}
                <pre
                  className="max-h-[360px] overflow-auto rounded-md border border-border bg-gray-25 p-2.5 font-mono text-xs leading-xs text-gray-800"
                  data-testid="node-spec"
                >
                  {out.technical.stored}
                </pre>
              </div>
            </details>
          </details>
        </div>
      ) : null}
    </div>
  )
}

/**
 * "Share → Location: shared location", the step's name opening it on the canvas; with the
 * canvas's facts, a way out also says whether it is a failure, loops back, or is not drawn.
 */
function StepLinks({
  links,
  testId,
  onFocus,
  exits,
}: {
  links: ReadOutLink[]
  testId: string
  onFocus: (nodeId: string) => void
  /** This step's ways out as the canvas draws them; null where it has none to give. */
  exits: readonly ExitInfo[] | null
}) {
  return (
    <ul className="flex flex-col gap-1" data-testid={testId}>
      {textKeys(links, (l) => `${l.words}→${l.stepId}`).map(([key, l]) => {
        const exit = exits?.find((e) => e.target === l.stepId && e.words === l.words) ?? null

        return (
          <li
            key={key}
            className="flex flex-wrap items-baseline gap-x-1.5 text-sm leading-sm text-gray-700"
          >
            <span data-testid="exit-words">{l.words}</span> →
            <button
              type="button"
              onClick={() => onFocus(l.stepId)}
              className="text-left font-medium text-primary hover:text-primary-hover hover:underline"
            >
              {l.stepName}
            </button>
            {exit ? <ExitTags exit={exit} /> : null}
          </li>
        )
      })}
    </ul>
  )
}

/** The canvas's words on a way out, as its drawer shows them. */
function ExitTags({ exit }: { exit: ExitInfo }) {
  return (
    <>
      {exit.failure ? (
        <span className="rounded-xs bg-danger-bg px-1.5 text-xs leading-[18px] text-danger-text">
          failure
        </span>
      ) : null}
      {exit.loop ? (
        <span className="rounded-xs bg-subtle px-1.5 text-xs leading-[18px] text-text-secondary">
          ↺ loop
        </span>
      ) : null}
      {exit.drawnAs ? null : (
        <span className="rounded-xs bg-subtle px-1.5 text-xs leading-[18px] text-text-tertiary">
          not drawn
        </span>
      )}
    </>
  )
}
