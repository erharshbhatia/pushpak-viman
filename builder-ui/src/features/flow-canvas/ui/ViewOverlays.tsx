/**
 * What the views draw over a canvas: the step strip of a shown path (each step
 * opens its card; a route being picked offers the last step's ways out), and the outline,
 * a readable script of the whole workflow whose every line opens its card, with "Copy as text".
 * The canvas stays drawn underneath, so going back to it is instant.
 */
import { XIcon } from "@phosphor-icons/react"
import { useMemo, useState } from "react"

import { insideVisits, keyValue, marksOf, markWords, upTo } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { textKeys } from "@/shared/lib/text-keys"
import { Button } from "@/shared/ui/button"

import {
  lineText,
  outlineText,
  partText,
  type OutlineLine,
  type OutlinePart,
} from "../model/outline"

import "./run.css"
import "./views.css"
import type { CanvasViews } from "../model/use-canvas-views"

/**
 * The screen room the step strip takes on the canvas's right: its 300 px width and 12 px from
 * the edge (`.path-strip` in views.css), plus 12 px clear. Fit keeps the flow out of it.
 */
export const PATH_STRIP_ROOM = 324

/** The room the views' overlays take on the canvas's right, for the canvas's Fit. */
export function overlayRight(views: CanvasViews): number {
  return views.mode === "canvas" && views.path ? PATH_STRIP_ROOM : 0
}

/** What the views draw over the canvas: a shown path's step strip, or the outline. */
export function ViewOverlays({ views }: { views: CanvasViews }) {
  return (
    <>
      {views.mode === "canvas" && views.path && <PathStrip views={views} />}
      {views.mode === "outline" && <OutlinePanel views={views} />}
    </>
  )
}

/**
 * A test chat's steps: what each came to, one value that says so, and a replay that lights
 * the run one step at a time.
 */
function RunSteps({ views }: { views: CanvasViews }) {
  const run = defined(views.run, "views.run")
  const steps = defined(views.path, "views.path").steps
  const marks = useMemo(() => marksOf(run), [run])
  // Each listed step's visit, mark, steps run inside and value, worked out once per run.
  const rows = useMemo(() => {
    const bySeq = new Map<number | undefined, (typeof run.own)[number]>()

    for (const v of run.own) if (!bySeq.has(v.seq)) bySeq.set(v.seq, v)

    const depth = run.own[0]?.depth ?? 0

    return steps.map((step) => {
      const visit = bySeq.get(step.seqs?.at(-1))
      const mark = visit ? marksOf({ ...run, until: visit.seq }).get(step.nodeId) : undefined
      // What it ran, up to the step shown.
      const inside =
        visit?.node_type === "SUBGRAPH"
          ? new Set(
              upTo(insideVisits(run.report, { nodeId: step.nodeId, depth }), run.until).map(
                (v) => v.node_id,
              ),
            ).size
          : 0
      const value = visit ? keyValue(visit) : null

      return { mark, inside, value }
    })
  }, [run, steps])
  const last = steps.length - 1
  const at = views.at ?? last
  const go = (index: number) => {
    views.replay(index >= last ? null : index)
    views.open(defined(steps[index], "steps[index]").nodeId, false)
  }

  return (
    <>
      <fieldset className="run-replay" aria-label="Replay">
        <Button
          variant="outline"
          size="sm"
          disabled={at <= 0}
          data-testid="run-prev"
          onClick={() => go(at - 1)}
        >
          ◀ Back
        </Button>
        <span data-testid="run-at">
          Step {at + 1} of {steps.length}
        </span>
        <Button
          variant="outline"
          size="sm"
          disabled={at >= last}
          data-testid="run-next"
          onClick={() => go(at + 1)}
        >
          Next ▶
        </Button>
      </fieldset>
      <ol className="path-steps run-steps">
        {textKeys(steps, (step) => step.nodeId).map(([key, step], i) => {
          const { mark, inside, value } = defined(rows[i], "rows[i]")
          const shown = i === at

          return (
            <li key={key} className={i > at ? "is-later" : undefined}>
              <button
                type="button"
                className="link"
                data-testid="path-step"
                data-node={step.nodeId}
                aria-current={shown ? "step" : undefined}
                onClick={() => go(i)}
              >
                {i + 1}. {views.stepName(step.nodeId)}
              </button>{" "}
              {mark && (
                <span className={`run-chip is-${mark.state}`} data-testid="run-chip">
                  {markWords({
                    ...mark,
                    count: shown ? (marks.get(step.nodeId)?.count ?? mark.count) : mark.count,
                  })}
                </span>
              )}
              {inside > 0 && <span className="muted"> {inside} steps inside</span>}
              {value && <div className="run-hint-value">{value}</div>}
            </li>
          )
        })}
      </ol>
    </>
  )
}

function PathStrip({ views }: { views: CanvasViews }) {
  const path = defined(views.path, "views.path")
  const picking = path.source.kind === "route"

  return (
    <aside className="path-strip" data-testid="path-strip" aria-label={`Path: ${path.label}`}>
      <header>
        <strong>{path.label}</strong>
        <Button variant="ghost" size="icon-sm" aria-label="Clear path" onClick={views.clear}>
          <XIcon aria-hidden="true" />
        </Button>
      </header>
      {path.approximate && path.steps.length > 0 && (
        <p className="muted path-approx" data-testid="path-approximate">
          The test names no steps: this path is worked out from what its script says.
        </p>
      )}
      {path.steps.length === 0 ? (
        <p className="muted">This test names no step of this workflow.</p>
      ) : null}
      {path.steps.length > 0 && views.run ? <RunSteps views={views} /> : null}
      {path.steps.length > 0 && !views.run ? (
        <ol className="path-steps">
          {textKeys(path.steps, (step) => step.nodeId).map(([key, step], i) => (
            <li key={key}>
              <button
                type="button"
                className="link"
                data-testid="path-step"
                data-node={step.nodeId}
                onClick={() => views.open(step.nodeId)}
              >
                {i + 1}. {views.stepName(step.nodeId)}
              </button>
            </li>
          ))}
        </ol>
      ) : null}
      {picking && (
        <div className="path-route" data-testid="path-route">
          {views.routeExits.length === 0 ? (
            <p className="muted">The route ends here.</p>
          ) : (
            <>
              <p className="muted">Go on by:</p>
              <ul>
                {views.routeExits.map((exit) => (
                  <li key={exit.edgeId}>
                    <button type="button" data-testid="route-exit" onClick={() => views.take(exit)}>
                      {exit.words} → {views.stepName(exit.target)}
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
          {path.steps.length > 1 && (
            <Button variant="link" size="sm" onClick={views.back}>
              ← Undo the last step
            </Button>
          )}
        </div>
      )}
      <p className="muted path-hint">Esc clears the path.</p>
    </aside>
  )
}

function OutlinePanel({ views }: { views: CanvasViews }) {
  const { outline } = views
  const [copied, setCopied] = useState<string | null>(null)
  const copy = async () => {
    const text = outlineText(outline)

    try {
      await navigator.clipboard.writeText(text)
      setCopied("Copied. Paste it anywhere to share.")
    } catch {
      setCopied("Could not copy: select the text and copy it instead.")
    }
  }

  return (
    <section className="outline-panel" data-testid="outline" aria-label="Outline">
      <header>
        <h2>{outline.title}</h2>
        <div className="outline-actions">
          <Button
            variant="outline"
            size="sm"
            data-testid="outline-copy"
            onClick={() => void copy()}
          >
            Copy as text
          </Button>
          <Button variant="link" size="sm" onClick={() => views.setMode("canvas")}>
            Back to the canvas
          </Button>
        </div>
        {copied && (
          <p className="muted">
            <output data-testid="outline-copied">{copied}</output>
          </p>
        )}
      </header>
      <div className="outline-lines">
        {textKeys(outline.lines, lineText).map(([key, line]) => (
          <Line key={key} line={line} open={views.open} />
        ))}
      </div>
    </section>
  )
}

function Line({ line, open }: { line: OutlineLine; open: (nodeId: string) => void }) {
  return (
    <div
      className={`outline-line outline-${line.role}`}
      style={{ paddingLeft: `${line.depth * 1.6 + 1.4}em` }}
      data-testid="outline-line"
      data-node={line.nodeId ?? undefined}
      title={lineText(line).trim()}
    >
      {line.bullet && <span className="outline-bullet">– </span>}
      {textKeys(line.parts, (part) => `${part.kind}:${part.text}`).map(([key, part]) => (
        <LinePart key={key} line={line} part={part} open={open} />
      ))}
    </div>
  )
}

/** One part of an outline line: plain text, the line's own step, or a link to a step. */
function LinePart({
  line,
  part,
  open,
}: {
  line: OutlineLine
  part: OutlinePart
  open: (nodeId: string) => void
}) {
  if (part.kind !== "text")
    return (
      <button
        type="button"
        className={`link outline-${part.kind}`}
        data-testid={part.kind === "step" ? "outline-step" : "outline-ref"}
        data-node={part.nodeId}
        onClick={() => open(part.nodeId)}
      >
        {partText(line, part)}
      </button>
    )

  // A line that is only its step's text opens that step.
  if (line.nodeId && line.role !== "heading" && line.parts.length === 1)
    return (
      <button
        type="button"
        className="link"
        onClick={() => open(defined(line.nodeId, "line.nodeId"))}
      >
        {part.text}
      </button>
    )

  return <span>{part.text}</span>
}
