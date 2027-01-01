import { Link } from "react-router-dom"

import { coverageView, rootCanvasNode } from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import type { Coverage } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"

/** No spec given: one shared empty document, the same value every render. */
const NO_SPEC: JsonObject = {}

/** How much of the workflow the tests cover. */
export function CoverageSummary({
  coverage,
  graphId,
  spec = NO_SPEC,
  embedded = false,
  ran,
}: {
  coverage: Coverage
  graphId: string
  spec?: JsonObject
  /** Inside the Tests tab's section, which names it: no panel or heading of its own. */
  embedded?: boolean
  /** Whether these changes have a test run, when the page knows it. */
  ran?: boolean
}) {
  const view = coverageView(coverage, ran)

  return (
    <section
      className={cn(!embedded && "settings-panel", "coverage-summary")}
      aria-label="Coverage"
    >
      {!embedded && (
        <h2>
          {view.label}{" "}
          <HelpLink
            to={helpRef.topic({ topic: TOPICS.scenarios, anchor: "coverage" })}
            label="coverage"
          />
        </h2>
      )}
      <progress max={100} value={view.percent} aria-label={view.label} />
      {view.note && <p className="text-text-tertiary">{view.note}</p>}
      <details>
        <summary>Ways not covered ({view.uncovered.length})</summary>
        <ul>
          {view.uncovered.map((edge) => (
            <li key={edge.id}>
              <Link
                to={`${routes.draft(graphId)}?focus=${encodeURIComponent(rootCanvasNode(edge.node, spec))}`}
              >
                {edge.label}
              </Link>
            </li>
          ))}
        </ul>
      </details>
    </section>
  )
}
