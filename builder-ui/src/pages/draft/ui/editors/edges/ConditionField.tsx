/**
 * A condition field in a node editor: the condition builder (`pages/draft/ui/conditions`) wired
 * to the editor environment — the data scope of the working document (plus the field's local
 * names) in the catalog's words, the live check through `POST /validate/expression`, and `CelInput` as the
 * "Edit as expression" editor. Used for edge `when`, the BRANCH routes and the node guard.
 */
import { useCallback } from "react"

import { useEditorEnv } from "../../../model/editors/env"
import { useWordedScope } from "../../../model/editors/scope"
import { ConditionBuilder } from "../../conditions/ConditionBuilder"
import { CelInput } from "../widgets/CelInput"

const NO_LOCALS: readonly string[] = []

/** A condition field's value, where it sits in the node, and its node-local names. */
export interface ConditionFieldProps {
  id: string
  value: string
  onChange: (text: string) => void
  /** Where the condition sits (`nodes.<id>.guard`): checks report against it. */
  yamlPath: string
  locals?: readonly string[]
  /** data-testid of the expression input; the builder's parts are `<testId>-…`, its check `check-<testId>`. */
  testId: string
  /** Empty means "always" (the guard). */
  optional?: boolean
  emptyText?: string
  lead?: string
}

/** A condition built from the scope's fields, with a live check of the expression. */
export function ConditionField({
  id,
  value,
  onChange,
  yamlPath,
  locals = NO_LOCALS,
  testId,
  ...rest
}: ConditionFieldProps) {
  const env = useEditorEnv()
  const localKey = locals.join(",")
  // In the catalog's words and marked with what is saved before this node.
  const fields = useWordedScope(locals)
  const check = useCallback(
    (text: string) =>
      env.checkExpression({ source: text, yamlPath, locals: localKey ? localKey.split(",") : [] }),
    [env, yamlPath, localKey],
  )

  return (
    <ConditionBuilder
      {...rest}
      value={value}
      onChange={onChange}
      fields={fields}
      check={check}
      testId={testId}
      renderExpression={(expression) => (
        <CelInput
          id={id}
          value={expression.value}
          onChange={expression.onChange}
          yamlPath={yamlPath}
          locals={locals}
          placeholder="condition, e.g. size(ctx.accounts) == 1"
          testId={testId}
        />
      )}
    />
  )
}
