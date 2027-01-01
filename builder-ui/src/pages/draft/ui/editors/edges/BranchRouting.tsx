/**
 * The BRANCH editor:
 * "Route by: (•) conditions — if / else if / otherwise ( ) the value of a field".
 *
 * - Conditions: "If [condition builder] go to [node]" rows, reorderable, "+ another condition",
 *   and "Otherwise go to [node]"; stored as the guarded `next` list (the user never types
 *   `next`, an edge label or CEL).
 * - Value: "Field: [picker]" (`switch`); an enum or yes/no field lists every value as a row
 *   "PAID → [node]" (unrouted values go to "Anything else", the `default` edge); a text or
 *   number field takes typed cases, checked by one rule on add and rename. A case that can't
 *   match the field's values is flagged inline.
 * - Switching modes with routes in place asks first and never converts silently.
 * - `skip`, `error`, `timeout` and `unknown` are never cases: they are the split's other ways
 *   out, plain rows like every other panel's.
 */
import { useState } from "react"

import { textOf, removeLabel, type OutgoingLabel } from "@/entities/flow"
import { HelpLink, helpRef } from "@/features/help"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Label } from "@/shared/ui/label"
import { RadioGroup, RadioGroupItem } from "@/shared/ui/radio-group"

import {
  branchModeOf,
  modeSwitchLoss,
  NEXT,
  OTHER_EXITS,
  routeLabel,
  strayLabels,
  toConditionsMode,
  toValueMode,
  type BranchMode,
} from "../../../model/editors/edges/branch-model"
import { exitWords, type ExitWordsContext } from "../../../model/editors/exits/plain-exits"
import * as look from "../../../model/editors/look"
import type { RoutingEditorProps } from "../../../model/editors/types"
import { AddExit, ExitRow } from "../exits/ExitRows"
import { ConditionsView } from "./BranchConditions"
import { ValueView } from "./BranchValue"

/** A BRANCH's routing: if/otherwise conditions, or routes by the value of a field. */
export function BranchRouting(props: RoutingEditorProps) {
  const { config, labels, onConfig, onEdges } = props
  // The stored data decides when it can: a switch is value mode, a `next` edge (and no switch)
  // is conditions mode (e.g. after an undo). Otherwise the last choice holds, so clearing the
  // field in value mode never flips the mode by itself.
  const [chosen, setChosen] = useState<BranchMode>(() => branchModeOf(config))
  const mode = currentMode({ config, labels, chosen })
  const [confirm, setConfirm] = useState<{ to: BranchMode; loss: string } | null>(null)

  const apply = (to: BranchMode) => {
    setConfirm(null)
    setChosen(to)

    if (to === "value") {
      const next = toValueMode(labels)

      if (next.length !== labels.length) onEdges(next)

      return
    }

    const after = toConditionsMode(config, labels)

    if (textOf(config.switch) !== "") onConfig(after.config)

    if (after.labels.length !== labels.length) onEdges(after.labels)
  }
  const ask = (to: BranchMode) => {
    if (to === mode) return

    const loss = modeSwitchLoss({ mode, labels, switchText: textOf(config.switch) })

    if (loss) setConfirm({ to, loss })
    else apply(to)
  }

  return (
    <div className="branch-routing" data-testid="branch-routing">
      <fieldset className="branch-mode" data-testid="branch-mode">
        <legend>
          Split by{" "}
          <HelpLink
            to={helpRef.node({ type: "BRANCH", anchor: "edges" })}
            label="how a split works"
            testId="help-branch-routing"
          />
        </legend>
        <RadioGroup
          className="flex flex-col gap-2"
          aria-label="Split by"
          value={mode}
          onValueChange={(next) => ask(next === "value" ? "value" : "conditions")}
        >
          <Label className="items-center gap-2 font-regular">
            <RadioGroupItem value="conditions" data-testid="branch-mode-conditions" />
            questions, in order (if … otherwise)
          </Label>
          <Label className="items-center gap-2 font-regular">
            <RadioGroupItem value="value" data-testid="branch-mode-value" />
            one detail’s value
          </Label>
        </RadioGroup>
      </fieldset>
      {confirm && (
        <div
          className="branch-confirm"
          role="alertdialog"
          aria-label="Switch routing mode"
          data-testid="branch-mode-confirm"
        >
          <span>
            Splitting by {confirm.to === "value" ? "one detail’s value" : "questions"}:{" "}
            {confirm.loss}.
          </span>
          <div className="row flex flex-wrap items-center gap-x-2 gap-y-1.5">
            <Button
              variant="destructive"
              size="sm"
              data-testid="branch-mode-confirm-yes"
              onClick={() => apply(confirm.to)}
            >
              Remove and switch
            </Button>
            <Button
              variant="outline"
              size="sm"
              data-testid="branch-mode-confirm-no"
              onClick={() => setConfirm(null)}
            >
              Keep {mode === "value" ? "the cases" : "the conditions"}
            </Button>
          </div>
        </div>
      )}
      {mode === "conditions" ? <ConditionsView {...props} /> : <ValueView {...props} />}
      <StrayLabels mode={mode} labels={labels} onEdges={onEdges} />
      <OtherExits {...props} />
    </div>
  )
}

interface CurrentModeInput {
  config: JsonObject
  labels: readonly OutgoingLabel[]
  chosen: BranchMode
}

/** The mode on screen: a switch means value mode, else a `next` edge means conditions mode. */
function currentMode({ config, labels, chosen }: CurrentModeInput): BranchMode {
  if (branchModeOf(config) === "value") return "value"

  return labels.some((g) => g.label === NEXT) ? "conditions" : chosen
}

// --- the rest ------------------------------------------------------------------------------

/** Labels the current mode doesn't use: listed with a remove button, never dropped silently. */
function StrayLabels({
  mode,
  labels,
  onEdges,
}: {
  mode: BranchMode
  labels: OutgoingLabel[]
  onEdges: (l: OutgoingLabel[]) => void
}) {
  const stray = strayLabels(mode, labels)

  // (A case holding a guarded list is noted on its own row: "kept as stored".)
  if (stray.length === 0) return null

  return (
    <div className={look.note.warning} data-testid="branch-stray">
      {stray.map((label) => (
        <div key={label} className="row flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <span>
            <code>{label}</code> is not used when routing by{" "}
            {mode === "value" ? "the value of a field" : "conditions"}.
          </span>
          <Button variant="outline" size="sm" onClick={() => onEdges(removeLabel(labels, label))}>
            remove
          </Button>
        </div>
      ))}
    </div>
  )
}

/**
 * The split's other ways out (something goes wrong, time runs out, information is missing) as the
 * other panels show theirs: plain rows "If something goes wrong → [step]" and "+ another way
 * out…", never the codes ("Other exits · error: … + exit").
 */
function OtherExits({ nodeId, config, labels, onEdges, targets }: RoutingEditorProps) {
  const present = OTHER_EXITS.filter((label) => labels.some((g) => g.label === label))
  // `skip` belongs to the guard ("Only run this step if…"), which adds and removes it.
  const addable = OTHER_EXITS.filter((label) => label !== "skip" && !present.includes(label))
  const words: ExitWordsContext = { type: "BRANCH", config }

  return (
    <div className="branch-exits exit-rows" data-testid="branch-other-exits">
      {present.map((label) => (
        <ExitRow
          key={label}
          nodeId={nodeId}
          label={label}
          words={exitWords(label, words)}
          required={false}
          labels={labels}
          onEdges={onEdges}
          targets={targets}
          allowed={[]}
          removable={label !== "skip"}
          warning={null}
        />
      ))}
      <AddExit
        addable={addable}
        words={words}
        targets={targets}
        onAdd={(label, to) => onEdges(routeLabel({ labels, label, to }))}
      />
    </div>
  )
}
