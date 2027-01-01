/**
 * The diff's side panel: what changed in plain words, cards by
 * name and messages with their wording before and after; clicking a line
 * focuses its card on the canvas. The structural list stays under "Details for developers".
 */
import { CheckCircleIcon } from "@phosphor-icons/react"

import type { GraphDiff } from "@/entities/flow"
import { isEmptyDiff } from "@/entities/flow"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"

import type { PlainChange } from "../model/plainDiff"
import { DeveloperDetails } from "./DeveloperDetails"
import { KIND_LOOK } from "./look"

const eyebrow = "text-xs leading-xs font-medium tracking-[0.04em] text-text-tertiary uppercase"

export function ChangeList({
  diff,
  changes,
  a,
  b,
  aLabel,
  bLabel,
  selected,
  onFocus,
}: {
  diff: GraphDiff
  changes: readonly PlainChange[]
  a: JsonObject
  b: JsonObject
  aLabel: string
  bLabel: string
  selected: string | null
  onFocus: (nodeId: string) => void
}) {
  if (isEmptyDiff(diff))
    return (
      <div className="flex flex-col">
        <h2 className={cn(eyebrow, "border-b border-border px-5 pt-4.5 pb-3.5")}>Changes</h2>
        <div className="flex flex-col items-start gap-2 px-5 py-7">
          <CheckCircleIcon aria-hidden="true" className="size-5 text-success" />
          <p data-testid="no-changes" className="text-base leading-sm font-medium text-text">
            No differences between {aLabel} and {bLabel}.
          </p>
        </div>
      </div>
    )

  return (
    <div data-testid="change-list" className="flex flex-col">
      <div className="flex flex-col gap-1 border-b border-border px-5 pt-4.5 pb-3.5">
        <h2 className={eyebrow}>Changes</h2>
        <p data-testid="diff-summary" className="text-sm leading-sm text-text-secondary">
          <span className="text-lg leading-lg font-semibold tracking-snug text-text">
            {changes.length} change{changes.length === 1 ? "" : "s"}
          </span>{" "}
          from {aLabel} to {bLabel}
        </p>
      </div>
      <ul className="flex flex-col py-2" data-testid="plain-changes">
        {textKeys(changes, (c) => c.text).map(([key, c]) => (
          <ChangeRow
            key={key}
            change={c}
            current={c.nodeId !== null && c.nodeId === selected}
            onFocus={onFocus}
          />
        ))}
      </ul>
      <DeveloperDetails
        diff={diff}
        a={a}
        b={b}
        aLabel={aLabel}
        bLabel={bLabel}
        selected={selected}
        onFocus={onFocus}
      />
    </div>
  )
}

/** One plain line: its kind's marker, the words (a button when it is about a card), the wording. */
function ChangeRow({
  change: c,
  current,
  onFocus,
}: {
  change: PlainChange
  current: boolean
  onFocus: (nodeId: string) => void
}) {
  const look = KIND_LOOK[c.kind]
  const nodeId = c.nodeId

  return (
    <li
      data-testid="plain-change"
      data-kind={c.kind}
      className={cn(
        "flex gap-2.5 border-l-2 py-1.75 pr-5 pl-4.5",
        current ? "border-primary bg-primary-subtle" : "border-transparent",
      )}
    >
      <span className="flex h-5 w-4 shrink-0 items-center justify-center">
        <span
          aria-hidden="true"
          className={cn(
            "flex size-4 items-center justify-center rounded-full border font-mono text-[11px] leading-[14px] font-semibold",
            look.marker,
          )}
        >
          {look.symbol}
        </span>
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        {nodeId === null ? (
          <span className="text-sm leading-sm text-text-secondary">{c.text}</span>
        ) : (
          <button
            type="button"
            onClick={() => onFocus(nodeId)}
            aria-current={current}
            className={cn(
              "w-fit rounded-xs border-0 bg-transparent p-0 text-left text-sm leading-sm hover:text-primary hover:underline",
              current ? "font-medium text-primary" : "text-text",
            )}
          >
            {c.text}
          </button>
        )}
        {c.before !== undefined || c.after !== undefined ? (
          <div className="flex flex-col gap-1 rounded-md border border-border bg-gray-25 px-2.5 py-2">
            {c.before === undefined ? null : (
              <Wording
                testId="wording-before"
                label="Before"
                tone="text-danger-text"
                text={c.before}
              />
            )}
            {c.after === undefined ? null : (
              <Wording
                testId="wording-after"
                label="After"
                tone="text-success-text"
                text={c.after}
              />
            )}
          </div>
        ) : null}
      </div>
    </li>
  )
}

function Wording({
  testId,
  label,
  tone,
  text,
}: {
  testId: string
  label: string
  tone: string
  text: string
}) {
  return (
    <div className="flex gap-2" data-testid={testId}>
      <span className={cn("w-11 shrink-0 text-xs leading-[18px] font-medium", tone)}>{label}:</span>
      <span className="min-w-0 flex-1 text-sm leading-[18px] break-words text-gray-700">
        {text}
      </span>
    </div>
  )
}
