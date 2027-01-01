/**
 * FETCH in plain words: "What to look up" (a tool),
 * "Using" (its inputs, filled in by themselves when a saved value clearly matches), and a line
 * saying where the answer is kept — saved automatically under the step's name. A second
 * lookup in the same step is "+ Also look up…"; the call's name, the save target and "continue
 * if it fails" sit in a small "more" per lookup. The refusal reasons the tool declares are
 * ways out (`ExitRows`).
 */

import { humanise, uniqueId } from "@/entities/flow"
import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { asObject, type JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { autoFillInputs } from "../../../model/editors/autofill/auto-inputs"
import { useNodeWriter } from "../../../model/editors/autofill/use-auto-save"
import { useEditorEnv } from "../../../model/editors/env"
import { slotOfPath } from "../../../model/editors/inline/model"
import type { FieldDef, NodeEditorProps } from "../../../model/editors/types"
import { useScope } from "../../values/FieldPicker"
import { FieldsForm } from "../FieldsForm"

/** A FETCH call's tool: what to look up (read tools only). */
export const LOOKUP_TOOL: FieldDef = {
  kind: "tool",
  access: "READ",
  path: ["tool"],
  label: "What to look up",
}
/** A FETCH call's tool inputs. */
export const LOOKUP_INPUT: FieldDef = {
  kind: "celMap",
  path: ["input"],
  label: "Using",
  keyLabel: "input",
  keys: { from: "toolInputs", toolPath: ["tool"] },
}
/** Whether the flow goes on when this lookup fails. */
export const LOOKUP_OPTIONAL: FieldDef = {
  kind: "boolean",
  path: ["optional"],
  label: "If this lookup fails, continue without it",
  help: "What it would have found then reads as unknown.",
}
/** Where a FETCH call saves what it found. */
export const LOOKUP_SAVE_AS: FieldDef = {
  kind: "ctxPath",
  path: ["save_as"],
  label: "Saved as (advanced)",
  help: "Saved automatically under the step’s name.",
}

/** The FETCH editor: the lookup, its inputs and where its answer is saved. */
export function LookupEditor({ config, onChange }: NodeEditorProps) {
  const env = useEditorEnv()
  const scope = useScope()
  const write = useNodeWriter(onChange)
  const calls = asObject(config.calls)
  const keys = Object.keys(calls)
  const shown = keys.length > 0 ? keys : [""]
  const rows = useRowKeys(shown.length)

  const setCall = (key: string, next: JsonObject) => {
    const before = asObject(calls[key])
    const toolChanged = next.tool !== before.tool
    let call = next

    if (toolChanged) {
      const tool = env.catalog.tools.find((t) => t.name === next.tool)
      const own = typeof call.save_as === "string" ? slotOfPath(call.save_as) : null

      if (tool)
        call = {
          ...call,
          input: autoFillInputs({
            inputs: tool.inputs,
            current: {},
            scope,
            spec: env.spec,
            ownSlots: own ? [own] : [],
          }),
        }
    }

    // The call's name is never shown; a first lookup is simply `lookup`.
    const name = key === "" ? uniqueId("lookup", keys) : key

    write({ ...config, calls: { ...calls, [name]: call } }, { refresh: toolChanged })
  }

  return (
    <div className="lookups" data-testid="lookups">
      {shown.map((key, index) => {
        const call: JsonObject = key === "" ? { tool: "", input: {} } : asObject(calls[key])
        const slot = typeof call.save_as === "string" ? slotOfPath(call.save_as) : null

        return (
          // Row keys follow the lookups: naming the first one must not remount its box mid-typing.
          <fieldset
            key={rows.keys[index]}
            className="nested lookup"
            data-testid={`lookup-${index}`}
          >
            <FieldsForm
              fields={[LOOKUP_TOOL, ...(call.tool ? [LOOKUP_INPUT] : [])]}
              scope={call}
              onChange={(next) => setCall(key, next)}
              base={["calls", key || "lookup"]}
            />
            {slot && (
              <div
                className="text-xs leading-xs text-text-tertiary"
                data-testid={`lookup-${key}-saved`}
              >
                Saved for later steps as “{humanise(slot)}”.
              </div>
            )}
            {key !== "" && (
              <details className="lookup-more">
                <summary className="text-xs leading-xs">more</summary>
                <FieldsForm
                  fields={[LOOKUP_OPTIONAL, LOOKUP_SAVE_AS]}
                  scope={call}
                  onChange={(next) => setCall(key, next)}
                  base={["calls", key]}
                />
                {keys.length > 1 && (
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => {
                      const { [key]: _removed, ...rest } = calls

                      rows.removed(index)
                      write({ ...config, calls: rest })
                    }}
                  >
                    Remove this lookup
                  </Button>
                )}
              </details>
            )}
          </fieldset>
        )
      })}
      {keys.length > 0 && (
        <Button
          variant="outline"
          size="sm"
          data-testid="lookup-add"
          onClick={() => {
            rows.added()
            write({
              ...config,
              calls: { ...calls, [uniqueId("lookup", keys)]: { tool: "", input: {} } },
            })
          }}
        >
          + Also look up…
        </Button>
      )}
    </div>
  )
}
