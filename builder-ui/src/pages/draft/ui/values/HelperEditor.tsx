/**
 * The "Helper" value mode: pick a helper ("first item of a list", "add a value to a
 * list", "if … then … else …", …) and fill its blanks; the CEL it writes is shown below. The
 * conditions (an if, "only items where") use the condition builder. A blank left empty writes
 * nothing, so a half-built helper never replaces the stored value.
 */
import { useCallback, useState } from "react"

import { isOneOf } from "@/shared/lib/guards"
import { OptionSelect } from "@/shared/ui/option-select"

import { useEditorEnv } from "../../model/editors/env"
import { useWordedScope } from "../../model/editors/scope"
import type { HelperEnv } from "../../model/values/helper-env"
import {
  emptyHelper,
  HELPER_KINDS,
  HELPER_LABELS,
  helperKindOf,
  printHelper,
  readHelper,
  type Helper,
} from "../../model/values/helpers"
import { HelperBlanks } from "./HelperBlanks"

/** The Helper value mode: a helper picker, its blanks, and the CEL it writes. */
export function HelperEditor({
  id,
  source,
  onSource,
  yamlPath,
  locals,
  testId,
}: {
  id: string
  source: string
  onSource: (source: string) => void
  yamlPath: string
  locals: readonly string[]
  testId: string
}) {
  const editor = useEditorEnv()
  const localKey = locals.join(",")
  // In the catalog's words, marked with what is saved before this node.
  const fields = useWordedScope(locals)
  const check = useCallback(
    (text: string) =>
      editor.checkExpression({
        source: text,
        yamlPath,
        locals: localKey ? localKey.split(",") : [],
      }),
    [editor, yamlPath, localKey],
  )
  const env: HelperEnv = { id, yamlPath, locals, fields, check }
  // `for` is the stored text the model stands for: read again when it changes from outside.
  const [state, setState] = useState(() => ({ model: readHelper(source), for: source }))

  if (state.for !== source) setState({ model: readHelper(source) ?? state.model, for: source })

  const model = state.model
  const printed = model ? printHelper(model) : ""

  const set = (next: Helper) => {
    const text = printHelper(next)

    setState({ model: next, for: text !== "" ? text : source })

    if (text !== "" && text !== source) onSource(text)
  }

  return (
    <div className="value-helper" data-testid={`${testId}-helper`}>
      <OptionSelect
        className="w-full font-regular"
        aria-label="helper"
        value={model ? helperKindOf(model) : ""}
        data-testid={`${testId}-helper-kind`}
        options={[
          { value: "", label: "— pick a helper —" },
          ...HELPER_KINDS.map((k) => ({ value: k, label: HELPER_LABELS[k] })),
        ]}
        onValueChange={(kind) => {
          if (!isOneOf(HELPER_KINDS, kind)) return

          setState({ model: emptyHelper(kind), for: source })
        }}
      />
      {model && <HelperBlanks helper={model} env={env} testId={testId} onHelper={set} />}
      {model && (
        <code className="value-helper-preview" data-testid={`${testId}-helper-preview`}>
          {printed || "fill in the blanks"}
        </code>
      )}
    </div>
  )
}
