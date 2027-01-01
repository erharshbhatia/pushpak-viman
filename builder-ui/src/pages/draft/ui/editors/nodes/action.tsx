/**
 * ACT in plain words: "What to do" (a tool),
 * "Using" (its inputs, filled in by themselves), "The customer confirms first", and two things
 * the author no longer sets by hand:
 *
 * - duplicate prevention, automatic from the tool's identity inputs (`values/idempotency.ts`),
 *   recomputed whenever those inputs change while it is automatic;
 * - status updates: a tool that declares the updates it starts (`ToolOut.callbacks`) has them
 * linked by the engine; the panel says so and writes nothing, and a later
 *   "Wait for an update" needs no key. "Advanced" keeps a hand-made `correlate`, which wins.
 *
 * The refusal reasons the tool declares are listed: an action can't route them yet (they all
 * take "If the system says no"), so a check before it routes them.
 */
import { textOf, humanise, callbacksOf } from "@/entities/flow"
import { isActionPlaceholderNote } from "@/features/start-workflow"
import type { ToolOut } from "@/shared/api/builder/dto"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { autoFillInputs } from "../../../model/editors/autofill/auto-inputs"
import { useNodeWriter } from "../../../model/editors/autofill/use-auto-save"
import { useEditorEnv } from "../../../model/editors/env"
import { reasonsOf } from "../../../model/editors/exits/exit-tools"
import { slotOfPath } from "../../../model/editors/inline/model"
import type { FieldDef, NodeEditorProps } from "../../../model/editors/types"
import { sourceTitle } from "../../../model/editors/waits/derive"
import { defaultKey, isAutomaticKey, keyInputsOf, keyName } from "../../../model/values/idempotency"
import { useScope } from "../../values/FieldPicker"
import { FieldsForm } from "../FieldsForm"

/** An ACT's tool: what to do (write tools only). */
export const ACTION_TOOL: FieldDef = {
  kind: "tool",
  access: "WRITE",
  path: ["tool"],
  label: "What to do",
}
/** An ACT's tool inputs. */
export const ACTION_INPUT: FieldDef = {
  kind: "celMap",
  path: ["input"],
  label: "Using",
  keyLabel: "input",
  keys: { from: "toolInputs", toolPath: ["tool"] },
}
/** Whether the customer must confirm before the action runs. */
export const ACTION_CONFIRM: FieldDef = {
  kind: "boolean",
  path: ["requires_confirmation"],
  label: "The customer confirms first",
  help: "Every way into this step must pass a yes/no question answered yes.",
}
/** An ACT's duplicate prevention key. */
export const ACTION_KEY: FieldDef = {
  kind: "idempotencyKey",
  path: ["idempotency_key"],
  label: "Duplicates",
}
/** How status updates link to the action when linked by hand. */
export const ACTION_CORRELATE = {
  kind: "object",
  path: ["correlate"],
  label: "Link status updates by hand",
  newValue: { source: "", key: "" },
  fields: [
    { kind: "eventSource", role: "correlation", path: ["source"], label: "From" },
    {
      kind: "cel",
      path: ["key"],
      label: "Which reference in the result",
      locals: ["result"],
      placeholder: "e.g. result.reference_no",
      help: "The reference the updates carry, read from what the action returned (result).",
    },
  ],
} satisfies FieldDef

/** The hand-made link a declared update would be (`result.<reference>`), to start from. */
function handMade(tool: ToolOut | undefined): JsonObject {
  const [first] = callbacksOf(tool)

  return first
    ? { source: first.source, key: `result.${first.reference}` }
    : { source: "", key: "" }
}

interface TitleOfInput {
  source: string
  title?: string | null
}

/** The ACT editor: the tool, its inputs, duplicates and status updates. */
export function ActionEditor({ nodeId, config, onChange }: NodeEditorProps) {
  const env = useEditorEnv()
  const scope = useScope()
  const write = useNodeWriter(onChange)
  const toolOf = (name: unknown) => env.catalog.tools.find((t) => t.name === name)
  const tool = toolOf(config.tool)
  const declared = callbacksOf(tool)
  const correlate = asObject(config.correlate)
  // Any `correlate` object replaces the declared updates in the engine, even an incomplete one.
  const byHand = config.correlate !== null && typeof config.correlate === "object"
  const handSource = textOf(correlate.source)
  const titleOf = ({ source, title }: TitleOfInput) =>
    title?.trim() ||
    sourceTitle(env.catalog.eventSources, source) ||
    `Updates from ${humanise(source)}`
  const reasons = reasonsOf(tool ? [tool] : [])

  const change = (next: JsonObject) => {
    const before = toolOf(config.tool)
    const after = toolOf(next.tool)
    let out = next
    const toolChanged = next.tool !== config.tool

    if (toolChanged && after) {
      const own = typeof next.save_as === "string" ? slotOfPath(next.save_as) : null

      out = {
        ...out,
        input: autoFillInputs({
          inputs: after.inputs,
          current: {},
          scope,
          spec: env.spec,
          ownSlots: own ? [own] : [],
        }),
      }
      // A link that only repeated the old tool's declaration goes: the new tool's own applies.
      const repeated =
        byHand &&
        callbacksOf(before).some(
          (c) => c.source === correlate.source && `result.${c.reference}` === correlate.key,
        )

      if (repeated) out = { ...out, correlate: null }
    }

    // Duplicate prevention follows the inputs while it is automatic. A new action starts from
    // the automatic key again: a key written for the old action's inputs
    // means nothing for the new one, and so does a note about picking the action.
    const key = typeof config.idempotency_key === "string" ? config.idempotency_key : ""
    // The tool's identity inputs (`identity_inputs`), else its required ones.
    const beforeInputs = before ? keyInputsOf(before) : []
    const automatic =
      (toolChanged && after !== undefined) ||
      (before
        ? isAutomaticKey({ source: key, inputs: beforeInputs, values: asObject(config.input) })
        : key === "")

    if (toolChanged && after && isActionPlaceholderNote(out.description)) {
      const { description: _note, ...rest } = out

      out = rest
    }

    if (after && automatic) {
      out = {
        ...out,
        idempotency_key: defaultKey({
          name: keyName(out, nodeId),
          inputs: keyInputsOf(after),
          values: asObject(out.input),
        }),
      }
    }

    write(out, { refresh: toolChanged })
  }

  const slot = typeof config.save_as === "string" ? slotOfPath(config.save_as) : null

  return (
    <div className="action" data-testid="action">
      <FieldsForm
        fields={[ACTION_TOOL, ...(config.tool ? [ACTION_INPUT] : []), ACTION_CONFIRM, ACTION_KEY]}
        scope={config}
        onChange={change}
        base={[]}
      />
      {declared.length > 0 && !byHand && (
        <div className="field" data-testid="action-updates">
          {declared.map((c) => (
            <div key={c.source}>
              {titleOf({ source: c.source, title: c.title })} are linked automatically.
            </div>
          ))}
          <div className="text-xs leading-xs text-text-tertiary">
            Add “Wait for an update” after this step to react to them.
          </div>
        </div>
      )}
      {byHand && (
        <div className="field" data-testid="action-updates">
          <div>
            {handSource
              ? `${titleOf({ source: handSource })} are linked by hand (Advanced).`
              : "A hand-made link is started but names no source yet (Advanced): no updates are linked."}
          </div>
        </div>
      )}
      {tool && tool.op_class !== "READ" && (
        <details
          className="text-xs leading-xs"
          data-testid="action-updates-advanced"
          open={byHand || undefined}
        >
          <summary>Advanced</summary>
          <p className="text-text-tertiary">
            {declared.length > 0
              ? "Only to link the updates another way than the system does."
              : "This action declares no status updates; link some by hand if the system sends them."}
          </p>
          <FieldsForm
            fields={[{ ...ACTION_CORRELATE, newValue: handMade(tool) }]}
            scope={config}
            onChange={(next) => write(next)}
            base={[]}
          />
        </details>
      )}
      {slot && (
        <div className="text-xs leading-xs text-text-tertiary" data-testid="action-saved">
          Saved for later steps as “{humanise(slot)}”.
        </div>
      )}
      {reasons.length > 0 && (
        <details className="text-xs leading-xs" data-testid="action-reasons">
          <summary>
            The system may refuse for {reasons.length} reason{reasons.length === 1 ? "" : "s"}
          </summary>
          <p className="text-text-tertiary">
            Each refusal takes “If the system says no”. To answer each reason differently, look it
            up first with the matching check, which offers one way out per reason.
          </p>
          <ul>
            {reasons.map((r) => (
              <li key={r.code}>{r.label}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
