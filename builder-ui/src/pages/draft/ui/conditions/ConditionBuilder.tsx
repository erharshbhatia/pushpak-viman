/**
 * The condition builder: rows of [field] [operator] [value] in
 * AND/OR groups, a plain-English preview, and a live check of the CEL it writes. A condition
 * the builder can't express shows read-only as a custom rule with "Show formula",
 * which opens the expression editor the caller passes in. Reusable: it knows nothing of nodes
 * or edges; callers give it the stored text, the data scope and the checker (see ./README.md).
 */
import { useState, type ReactNode } from "react"

import type { Group, ScopeEntry } from "@/entities/flow"
import { describeCondition, firstRow, printCondition } from "@/entities/flow"
import type { FieldCheck } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { Button } from "@/shared/ui/button"

import { builderCanShow, initial, rulesComplete } from "../../model/conditions/builder-state"
import { useLiveCheck } from "../editors/env"
import { CheckLine } from "../editors/widgets/CelInput"

import "./conditions.css"
import { GroupView } from "./ConditionGroup"

/** What the expression editor `renderExpression` draws is given. */
export interface ExpressionEditorProps {
  value: string
  onChange: (text: string) => void
}

export interface ConditionBuilderProps {
  /** The stored CEL text; '' is "no condition". */
  value: string
  /** Called with CEL text: the finished rows printed, '' when none is finished. */
  onChange: (text: string) => void
  /** What the condition may read: `dataScope(spec, types, locals)`. */
  fields: readonly ScopeEntry[]
  /** The expression editor "Edit as expression" opens (in node editors: `CelInput`). */
  renderExpression: (props: ExpressionEditorProps) => ReactNode
  /** The live check (`POST /validate/expression`) of the printed text; omitted: no check line. */
  check?: (text: string) => Promise<FieldCheck>
  /** Base of every data-testid: `<id>-rule-0-field`, `<id>-preview`, `check-<id>`, … */
  testId: string
  /** Empty means "always" (a guard): start with no rows and a "+ add a condition" button. */
  optional?: boolean
  /** What the preview says while there is no condition (optional only), e.g. "Always runs." */
  emptyText?: string
  /** Words before the preview ("when"). */
  lead?: string
}

/** Rows of field, operator and value in and/or groups, with a preview and a live check. */
export function ConditionBuilder(props: ConditionBuilderProps) {
  const { value, onChange, fields, testId, optional = false, lead = "when" } = props
  // `source` is the stored text the state stands for: what was read, or what the builder wrote.
  const [state, setState] = useState(() => ({ ...initial(value, optional), source: value }))

  if (value !== state.source) {
    // Changed from outside (undo, another editor, a node switch): read the stored text again.
    setState((s) => ({
      ...(s.view === "expression" ? s : initial(value, optional)),
      source: value,
    }))
  }

  const printed = state.view === "builder" ? printCondition(state.root) : value
  const checkKey =
    props.check && printed.trim() !== "" && state.view !== "expression" ? printed : null
  const checkState = useLiveCheck(checkKey, () => defined(props.check, "props.check")(printed))

  // Written only when every row is complete (or none is left): clearing one value while
  // editing never stores a weaker condition, or none at all (a guard would then always run).
  const emit = (root: Group) => {
    if (!rulesComplete(root)) {
      setState((s) => ({ ...s, view: "builder", root }))

      return
    }

    const text = printCondition(root)

    setState({ view: "builder", root, source: text })

    if (text !== value) onChange(text)
  }

  if (state.view === "expression") {
    return (
      <div className="condition expression" data-testid={`${testId}-expression`}>
        {props.renderExpression({
          value,
          onChange: (text) => {
            setState((s) => ({ ...s, source: text }))
            onChange(text)
          },
        })}
        <Button
          variant="link"
          size="sm"
          data-testid={`${testId}-use-builder`}
          disabled={!builderCanShow(value)}
          title={builderCanShow(value) ? undefined : "The builder cannot show this expression"}
          onClick={() => setState({ ...initial(value, optional), source: value })}
        >
          Use the condition builder
        </Button>
      </div>
    )
  }

  const editAsExpression = (
    <Button
      variant="link"
      size="sm"
      data-testid={`${testId}-edit-expression`}
      onClick={() => setState((s) => ({ ...s, view: "expression" }))}
    >
      Show formula
    </Button>
  )

  if (state.view === "custom") {
    return (
      <div className="condition custom" data-testid={`${testId}-custom`}>
        <div className="condition-custom-head">
          <span className="badge">custom rule</span> {editAsExpression}
        </div>
        <div className="text-text-tertiary">
          Set by a formula the builder can’t show; it is kept exactly as written.
        </div>
        <CheckLine state={checkState} testId={`check-${testId}`} quiet />
      </div>
    )
  }

  const root = state.root
  const words = describeCondition(root, fields)

  return (
    <div className="condition builder" data-testid={`${testId}-builder`}>
      {root.items.length === 0 ? (
        <div className="row flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <span className="text-text-tertiary">{props.emptyText ?? "No condition."}</span>
          <Button
            variant="outline"
            size="sm"
            data-testid={`${testId}-add-first`}
            onClick={() => emit(firstRow())}
          >
            + add a condition
          </Button>
          {editAsExpression}
        </div>
      ) : (
        <>
          <GroupView
            group={root}
            position={[]}
            root={root}
            fields={fields}
            testId={testId}
            onRoot={emit}
          />
          <div className="condition-foot">
            <span className="condition-preview" data-testid={`${testId}-preview`}>
              {words ? `${lead} ${words}` : "Pick a field to start."}
            </span>
            {editAsExpression}
          </div>
          <CheckLine state={checkState} testId={`check-${testId}`} quiet />
        </>
      )}
    </div>
  )
}
