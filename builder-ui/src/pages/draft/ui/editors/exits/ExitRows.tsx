/**
 * "Where it goes": every exit of the
 * node as a fixed plain row, "When they give a valid answer → [step]", in business order:
 *
 * 1. the exits the node always has (its required ones, a ready-made flow's outcomes), then
 *    the ones its settings add (an extra option, an early signal, a photo, a reply while
 *    waiting);
 * 2. for a lookup, the system's refusal reasons from the tool catalog, one named row each in
 *    the declared order, with "N of M handled" and where the rest go (the `error` exit);
 * 3. the other exits in use, and "+ another way out" for the rest.
 *
 * Nothing is typed: no edge labels, no codes. A guarded exit (a list with conditions) keeps
 * the branch editor. A required exit with no step yet reads "not connected yet".
 */
import { XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { stringsOf, addBranch, type OutgoingLabel, exitOptions } from "@/entities/flow"
import { ExitSelect, ExitTags } from "@/features/flow-canvas"
import { HelpLink, helpRef } from "@/features/help"
import { cn } from "@/shared/lib/cn"
import { asObject, type JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { routeLabel } from "../../../model/editors/edges/branch-model"
import { useEditorEnv } from "../../../model/editors/env"
import { addableLabels, reasonsOf, toolsOf } from "../../../model/editors/exits/exit-tools"
import { exitWords, type ExitWordsContext } from "../../../model/editors/exits/plain-exits"
import {
  BUSINESS_ERROR,
  declaredCodes,
  declaresNotFound,
  handledCount,
  NOT_FOUND,
  reasonLabel,
} from "../../../model/editors/exits/reasons"
import { messagePreview } from "../../../model/editors/inline/message"
import * as look from "../../../model/editors/look"
import type { EdgeTargetOption, LabelOption } from "../../../model/editors/types"
import { LabelGroup, TargetSelect } from "../edges/EdgesEditor"

/** The node, its edges and allowed labels, the steps to go to and labels to leave out. */
export interface ExitRowsProps {
  nodeId: string
  config: JsonObject
  labels: OutgoingLabel[]
  onEdges: (labels: OutgoingLabel[]) => void
  targets: readonly EdgeTargetOption[]
  /** Labels the node may take (catalog + config). */
  allowed: readonly LabelOption[]
  /** Labels another part of the panel routes (a question's `next` when its answers route). */
  hide?: readonly string[]
}

const SKIP = "skip"
const NO_HIDDEN: readonly string[] = []
/** An extra button's exit (`option.<id>`). */
const OPTION_PREFIX = "option."

/** A node's ways out in plain words: the main ones, refusal reasons and the rest. */
export function ExitRows({
  nodeId,
  config,
  labels,
  onEdges,
  targets,
  allowed,
  hide = NO_HIDDEN,
}: ExitRowsProps) {
  const env = useEditorEnv()
  const type = env.nodeType
  const info = env.catalog.nodeTypes.find((t) => t.type === type)
  const tools = toolsOf({ type, config, tools: env.catalog.tools })
  const routesReasons = (info?.optional_edge_prefixes ?? []).includes(BUSINESS_ERROR)
  const reasons = routesReasons ? reasonsOf(tools) : []
  const notFound =
    routesReasons && tools.some(declaresNotFound) ? `${BUSINESS_ERROR}${NOT_FOUND}` : null
  const words: ExitWordsContext = {
    type,
    config,
    reasonLabel: (code) =>
      reasonLabel(
        tools.find((t) => (t.business_errors ?? []).includes(code)),
        code,
      ),
    optionLabel: (id) => {
      const option = (Array.isArray(config.extra_options) ? config.extra_options : [])
        .map((o) => asObject(o))
        .find((o) => o.id === id)

      return typeof option?.label === "string"
        ? messagePreview({ spec: env.spec, responseId: option.label, chars: 40 })
        : id
    },
  }
  const used = new Set(labels.map((g) => g.label))
  const hidden = new Set([SKIP, ...hide])
  const common = new Set(info?.common_edges ?? [])

  const accepts = stringsOf(config.accept)
  const main = exitOptions({
    labels: allowed.flatMap((a) =>
      (!a.common || a.required) &&
      !a.label.startsWith(BUSINESS_ERROR) &&
      (a.label !== "attachment" || accepts.includes("attachment") || used.has("attachment")) &&
      !hidden.has(a.label)
        ? [a.label]
        : [],
    ),
    words: (l) => exitWords(l, words),
    ctx: { type: words.type },
  }).map((o) => o.label)
  const reasonExits = new Set([...reasons.map((r) => r.exit), ...(notFound ? [notFound] : [])])
  const others = labels.flatMap((g) =>
    !hidden.has(g.label) && !main.includes(g.label) && !reasonExits.has(g.label) ? [g.label] : [],
  )
  const addable = addableLabels({ type, common, used, main })
  const errorTarget = labels.find((g) => g.label === "error")?.targets[0]?.to ?? ""
  const errorName = targets.find((t) => t.id === errorTarget)?.label
  const declared = new Set(
    tools.flatMap((t) => declaredCodes(t)).map((c) => `${BUSINESS_ERROR}${c}`),
  )
  const typo = new Set(
    labels.flatMap((g) =>
      g.label.startsWith(BUSINESS_ERROR) && !declared.has(g.label) ? [g.label] : [],
    ),
  )

  const row = (label: string, required: boolean) => (
    <ExitRow
      key={label}
      nodeId={nodeId}
      label={label}
      words={exitWords(label, words)}
      required={required}
      labels={labels}
      onEdges={onEdges}
      targets={targets}
      allowed={allowed}
      removable={!required && used.has(label)}
      warning={
        typo.has(label) && routesReasons && tools.length > 0
          ? "The system does not declare this reason."
          : null
      }
    />
  )

  return (
    <div className="exit-rows flex flex-col gap-2.5" data-testid="exit-rows">
      {main.map((label) =>
        row(
          label,
          // An extra button must go somewhere: one left open stops the chat.
          allowed.some((a) => a.label === label && a.required) || label.startsWith(OPTION_PREFIX),
        ),
      )}
      {notFound && row(notFound, false)}
      {reasons.length > 0 && (
        <div
          className="exit-reasons flex flex-col gap-2.5 rounded-md border-l-[3px] border-border py-0.5 pl-3"
          data-testid="exit-reasons"
        >
          <div className="flex items-baseline gap-2 text-sm leading-[18px]">
            <strong className="font-semibold text-text">If the system refuses</strong>{" "}
            <span className="text-xs text-text-tertiary" data-testid="exit-reasons-count">
              {handledCount(reasons, labels)} of {reasons.length} handled
            </span>
          </div>
          {reasons.map((reason) => row(reason.exit, false))}
          <div className={look.hint} data-testid="exit-reasons-default">
            Not handled → go the same way as “{exitWords("error", words)}”
            {errorName ? ` (${errorName})` : ": hand to a person there"}.
          </div>
        </div>
      )}
      {others.map((label) => row(label, false))}
      <AddExit
        addable={addable}
        words={words}
        targets={targets}
        onAdd={(l, to) => onEdges(routeLabel({ labels, label: l, to }))}
      />
    </div>
  )
}

/** One way out as a plain row, "<words> → [step]" (shared with the split panel). */
export function ExitRow({
  nodeId,
  label,
  words,
  required,
  labels,
  onEdges,
  targets,
  allowed,
  removable,
  warning,
}: {
  nodeId: string
  label: string
  words: string
  required: boolean
  labels: OutgoingLabel[]
  onEdges: (labels: OutgoingLabel[]) => void
  targets: readonly EdgeTargetOption[]
  allowed: readonly LabelOption[]
  removable: boolean
  warning: string | null
}) {
  const env = useEditorEnv()
  const group = labels.find((g) => g.label === label)
  const testId = `edge-${label}`

  if (group && (group.form === "list" || group.targets.length > 1)) {
    return (
      <div className={cn("exit-row exit-row-guarded", rowCard)} data-testid={`exit-row-${label}`}>
        <div className="exit-words text-sm leading-[18px] font-medium text-text">{words}</div>
        <LabelGroup
          nodeId={nodeId}
          labels={labels}
          allowed={allowed}
          prefixes={[]}
          targets={targets}
          onChange={onEdges}
          group={group}
          required={required}
          problems={[]}
        />
      </div>
    )
  }

  const to = group?.targets[0]?.to ?? ""

  return (
    // The words, help, tags and actions on the first line; "→ [step]" on the second.
    <div
      className={cn(
        "exit-row flex flex-col",
        rowCard,
        to === "" && required && "exit-row-open border-warning-border",
      )}
      data-testid={`exit-row-${label}`}
    >
      <div className="exit-head flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <span
          className={cn(
            "exit-words text-sm leading-[18px] font-medium",
            to === "" && required ? "text-warning-text" : "text-text",
          )}
        >
          {words}
        </span>
        <span className="flex">
          <HelpLink
            to={helpRef.edgeLabel({ type: env.nodeType, label })}
            label={words}
            testId={`help-${testId}`}
          />
        </span>
        <span className="flex">
          <ExitTags label={label} />
        </span>
        {to !== "" && (
          <Button
            variant="link"
            size="sm"
            className="ms-auto"
            title="Go somewhere else when a condition holds"
            onClick={() => onEdges(addBranch({ labels, label, to }))}
          >
            + condition
          </Button>
        )}
        {to === "" && required && (
          <span className="exit-open ms-auto text-xs leading-xs text-warning-text">
            not connected yet
          </span>
        )}
        {removable && (
          <Button
            variant="ghost"
            size="icon-xs"
            className={cn(to === "" && "ms-auto")}
            aria-label={`Remove: ${words}`}
            onClick={() => onEdges(routeLabel({ labels, label, to: "" }))}
          >
            <XIcon aria-hidden="true" />
          </Button>
        )}
      </div>
      <div className="mt-3 flex items-center gap-x-2">
        <span className="flex size-3.5 shrink-0 items-center text-text-tertiary" aria-hidden>
          →
        </span>
        <span className="flex min-w-0 flex-1">
          <TargetSelect
            label={words}
            context={words}
            value={to}
            targets={targets}
            emptyLabel={required ? "— not connected yet —" : "— not handled —"}
            testId={`${testId}-target-0`}
            onChange={(next) => onEdges(routeLabel({ labels, label, to: next }))}
          />
        </span>
      </div>
      {warning && <div className={cn(look.note.warning, "mt-1.5")}>{warning}</div>}
    </div>
  )
}

/** A way out's card. */
const rowCard = "rounded-md border border-border px-3 py-2.5"

/** "+ another way out…": pick an exit by its words, then the step (shared with the split panel). */
export function AddExit({
  addable,
  words,
  targets,
  onAdd,
}: {
  addable: readonly string[]
  words: ExitWordsContext
  targets: readonly EdgeTargetOption[]
  onAdd: (label: string, to: string) => void
}) {
  const [label, setLabel] = useState("")
  const [to, setTo] = useState("")

  if (addable.length === 0) return null

  return (
    <div className="exit-add flex flex-wrap items-center gap-2" data-testid="exit-add">
      <ExitSelect
        frameClassName={label ? "min-w-0 flex-1" : "w-full"}
        className={label ? undefined : "border-dashed text-text-secondary hover:bg-subtle"}
        options={exitOptions({
          labels: addable,
          words: (l) => exitWords(l, words),
          ctx: { type: words.type },
        })}
        value={label}
        onChange={setLabel}
        ariaLabel="another way out"
        testId="exit-add-label"
        placeholder="+ another way out…"
      />
      {label && (
        <>
          <TargetSelect
            label="goes to"
            context={exitWords(label, words)}
            value={to}
            targets={targets}
            testId="exit-add-target"
            onChange={setTo}
            onCreated={(id) => {
              onAdd(label, id)
              setLabel("")
              setTo("")
            }}
          />
          <Button
            variant="outline"
            size="sm"
            data-testid="exit-add-apply"
            disabled={to === ""}
            onClick={() => {
              onAdd(label, to)
              setLabel("")
              setTo("")
            }}
          >
            Add
          </Button>
        </>
      )}
    </div>
  )
}
