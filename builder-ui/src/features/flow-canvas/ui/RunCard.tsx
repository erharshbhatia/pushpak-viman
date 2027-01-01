import { createContext, useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"

import { changesOf, cutValue, RUN_WORDS, visitDetails } from "@/entities/flow"
import type { PreviewTraversal } from "@/shared/api/builder/dto"
import { useEventListener } from "@/shared/hooks/use-event-listener"
/**
 * What a step received and produced in a test chat. Hovering a step shows it; a click (or
 * Enter on the step) pins it, so values can be selected and copied. One card at a time; Escape or
 * × closes a pinned one. It is drawn over the page, so a small canvas never cuts it off.
 */
import { lookup } from "@/shared/lib/guards"
import { textKeys } from "@/shared/lib/text-keys"

import type { Anchor, RunCardContent } from "../model/run-card"

import "./run.css"

const GAP = 10
/** How many input values a hover lists; a pinned card lists them all. */
const HOVER_VALUES = 8
/** A hovered card shows each value on one line, so the input never pushes the output off it. */
const OneLine = createContext(false)

/** A width and a height on screen: the card's, or the window's. */
interface Size {
  width: number
  height: number
}

/** Where the card is drawn: its top-left on screen (a type, so it is a style object too). */
type CardSpot = {
  left: number
  top: number
}

interface CardXInput {
  anchor: Anchor
  card: Size
  view: Size
}

/** The card's left edge: right of the step if it fits, else left of it, else the window's edge. */
function cardX({ anchor, card, view }: CardXInput): number {
  const right = anchor.right + GAP

  if (right + card.width <= view.width - GAP) return right

  const left = anchor.left - GAP - card.width

  if (left >= GAP) return left

  return view.width - GAP - card.width
}

interface PlaceCardInput {
  anchor: Anchor
  card: Size
  view: Size
}

/** Beside the step, on the side with room, and inside the window. */
export function placeCard({ anchor, card, view }: PlaceCardInput): CardSpot {
  const x = cardX({ anchor, card, view })
  const y = Math.min(anchor.top, view.height - GAP - card.height)

  return { left: Math.max(GAP, x), top: Math.max(GAP, y) }
}

/** What a step received and produced in a test chat, drawn beside it over the page. */
export function RunCard({ target, report, until, leftBy, onClose, onOpenStep }: RunCardContent) {
  const { mark, anchor, pinned, name } = target
  const seqs = mark.seqs.filter((seq) => until === null || seq <= until)
  const [picked, setPicked] = useState<number | null>(null)
  const seq = picked !== null && seqs.includes(picked) ? picked : seqs.at(-1)
  const details = seq === undefined ? null : visitDetails(report, seq)
  const ref = useRef<HTMLDivElement>(null)
  const [at, setAt] = useState<CardSpot | null>(null)

  // Measured with visit `seq` shown (its size decides the spot); with no visit there is no card.
  useLayoutEffect(() => {
    const el = ref.current

    if (!el || seq === undefined) return

    const size = { width: el.offsetWidth, height: el.offsetHeight }

    setAt(
      placeCard({
        anchor,
        card: size,
        view: { width: window.innerWidth, height: window.innerHeight },
      }),
    )
  }, [anchor, seq])

  // Escape closes the pinned card first (before the path, the drawer or the selection).
  useEventListener({
    target: "document",
    type: "keydown",
    handler: (event) => {
      if (event.key !== "Escape") return

      event.preventDefault()
      event.stopPropagation()
      onClose()
    },
    capture: true,
    enabled: pinned,
  })

  if (!details) return null

  const { visit, tools, decisions, models, took } = details
  const changes = changesOf(visit)
  const left = leftBy(visit)
  const state = visit.node_type === "SUBGRAPH" && !visit.edge_label ? "inside" : null
  const words =
    state === "inside" ? "went in" : (lookup(STATUS_WORDS, visit.status) ?? RUN_WORDS[mark.state])

  return createPortal(
    <div
      ref={ref}
      className={`run-card${pinned ? " is-pinned" : ""}`}
      style={at ?? { visibility: "hidden" }}
      role={pinned ? "dialog" : "tooltip"}
      aria-label={`${name}: what it received and produced`}
      data-testid="run-card"
      data-step={visit.node_id}
      data-pinned={pinned || undefined}
    >
      <header>
        <strong>{name}</strong>
        <span className={`run-chip is-${visit.status.toLowerCase()}`}>{words}</span>
        {took > 0 && <span className="run-muted">{took} ms</span>}
        {pinned && (
          <button type="button" className="run-close" aria-label="Close" onClick={onClose}>
            ×
          </button>
        )}
      </header>
      {seqs.length > 1 && (
        <div className="run-visits">
          {pinned ? (
            seqs.map((s, i) => (
              <button key={s} type="button" aria-pressed={s === seq} onClick={() => setPicked(s)}>
                Visit {i + 1}
              </button>
            ))
          ) : (
            <span className="run-muted">
              Visit {seqs.length} of {seqs.length}. Click the step to see the others.
            </span>
          )}
        </div>
      )}
      <OneLine.Provider value={!pinned}>
        <div className="run-body">
          {visit.reason && <p className="run-reason">Why it failed: {visit.reason}</p>}
          <Section title="Input" note="what the workflow knew when it came here">
            <Values values={visit.input ?? {}} empty="Nothing yet." />
          </Section>
          {textKeys(tools, (t) => `${t.at}:${t.tool}`).map(([key, tool]) => (
            <Section key={key} title={`System: ${tool.tool}`} note={callNote(tool)}>
              <Labelled label="Sent" value={tool.request} />
              <Labelled label="Got back" value={tool.response} />
            </Section>
          ))}
          {textKeys(decisions, (d) => `${d.decided_at}:${d.node_id}`).map(([key, decision]) => (
            <Section
              key={key}
              title="Decision"
              note={
                decision.is_unknown ? "a fact was missing" : `rule ${decision.matched_rule ?? "—"}`
              }
            >
              <Labelled label="Read" value={decision.inputs} />
              <Labelled label="Chose" value={decision.outcome} />
            </Section>
          ))}
          {textKeys(models, (m) => `${m.at}:${m.purpose}`).map(([key, model]) => (
            <Section
              key={key}
              title={`Model: ${model.purpose.toLowerCase()}`}
              note={`${model.model}, ${model.latency_ms} ms`}
            />
          ))}
          <Section title="Output">
            {visit.output !== null && visit.output !== undefined && (
              <Labelled label="Result" value={visit.output} />
            )}
            {changes.map((change) => (
              <div key={change.name} className="run-row">
                <span className="run-key">{change.name}</span>
                <span className="run-value">
                  {change.before !== undefined && (
                    <>
                      <Value value={change.before} /> <span className="run-muted">→</span>{" "}
                    </>
                  )}
                  {change.after === null ? (
                    <span className="run-muted">cleared</span>
                  ) : (
                    <Value value={change.after} />
                  )}
                </span>
              </div>
            ))}
            {visit.messages_sent ? (
              <p className="run-muted">
                Sent {visit.messages_sent} {visit.messages_sent === 1 ? "message" : "messages"} to
                the customer.
              </p>
            ) : null}
            {changes.length === 0 &&
              (visit.output === null || visit.output === undefined) &&
              !visit.messages_sent && <p className="run-muted">Nothing.</p>}
            {Object.keys(visit.audit ?? {}).length > 0 && (
              <Labelled label="Notes" value={visit.audit} />
            )}
          </Section>
          {left && <p className="run-muted">Went out by: {left}</p>}
        </div>
      </OneLine.Provider>
      {pinned && onOpenStep && (
        <footer>
          <button type="button" className="run-open" onClick={onOpenStep}>
            Open this step
          </button>
        </footer>
      )}
      {!pinned && <p className="run-hint">Click the step to keep this open.</p>}
    </div>,
    document.body,
  )
}

const STATUS_WORDS = {
  COMPLETED: "done",
  YIELDED: "asked the customer",
  WAITING: "waiting",
  FAILED: "failed",
} satisfies Record<string, string>

function callNote(tool: PreviewTraversal["tool_calls"][number]): string {
  const outcome = tool.outcome && tool.outcome !== tool.status ? `, ${tool.outcome}` : ""

  return `test system, ${tool.status.toLowerCase()}${outcome}${tool.latency_ms === null ? "" : `, ${tool.latency_ms} ms`}`
}

function Section({
  title,
  note,
  children,
}: {
  title: string
  note?: string
  children?: ReactNode
}) {
  return (
    <section>
      <h4>
        {title} {note && <span className="run-muted">{note}</span>}
      </h4>
      {children}
    </section>
  )
}

function Values({ values, empty }: { values: Record<string, unknown>; empty: string }) {
  const all = Object.entries(values)
  // The newest values are the ones the step most likely read.
  const entries = useContext(OneLine) ? all.slice(-HOVER_VALUES) : all

  if (all.length === 0) return <p className="run-muted">{empty}</p>

  return (
    <>
      {entries.length < all.length && (
        <p className="run-muted">{all.length - entries.length} earlier values, and:</p>
      )}
      {entries.map(([key, value]) => (
        <Labelled key={key} label={key} value={value} />
      ))}
    </>
  )
}

function Labelled({ label, value }: { label: string; value: unknown }) {
  if (value === undefined) return null

  return (
    <div className="run-row">
      <span className="run-key">{label}</span>
      <span className="run-value">
        <Value value={value} />
      </span>
    </div>
  )
}

/** Text as it is; numbers and yes/no values as JSON writes them. */
const scalarText = (value: unknown): string =>
  typeof value === "string" ? value : JSON.stringify(value)

function Value({ value }: { value: unknown }) {
  const oneLine = useContext(OneLine)
  const cut = cutValue(value)

  if (oneLine && value !== null && value !== undefined)
    return <code className="run-line">{cut ? `${cut.start}…` : scalarText(value)}</code>

  if (cut)
    return (
      <>
        {cut.start && <pre>{cut.start}…</pre>}
        <span className="run-muted">cut: {cut.size} characters in all</span>
      </>
    )

  if (value === null || value === undefined) return <span className="run-muted">none</span>

  if (typeof value === "object") return <pre>{JSON.stringify(value, null, 2)}</pre>

  return <code>{scalarText(value)}</code>
}
