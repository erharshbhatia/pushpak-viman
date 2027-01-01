/**
 * HANDOFF in business words: "Send to team" (every team the engine lists, by
 * its plain title; a name typed by hand only when it lists none), "Why we hand over" (plain reasons
 * as chips, codes made from the words), "Tell the customer", "Note for the agent" — written
 * for the author from what the conversation has collected, editable — and "Must be picked up
 * within".
 */
import { useMemo } from "react"

import { textOf, textValue, specResponses } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { useNodeWriter } from "../../../model/editors/autofill/use-auto-save"
import { useEditorEnv } from "../../../model/editors/env"
import { withMessageText } from "../../../model/editors/inline/message"
import { newResponseId } from "../../../model/editors/inline/model"
import { agentNote, knownTeams } from "../../../model/editors/nodes/handoff-note"
import type { FieldDef, NodeEditorProps } from "../../../model/editors/types"
import { FieldsForm } from "../FieldsForm"
import { PickOrName } from "../widgets/PickOrName"

/** The team a HANDOFF sends the conversation to. */
export const HANDOFF_QUEUE: FieldDef = { kind: "text", path: ["queue"], label: "Send to team" }
/** Why the conversation is handed over. */
export const HANDOFF_REASONS: FieldDef = {
  kind: "reasonCodes",
  path: ["reason_codes"],
  label: "Why we hand over",
  help: "Type a reason in your words and press Enter, or pick one used before.",
}
/** What the customer is told while handed over. */
export const HANDOFF_CUSTOMER: FieldDef = {
  kind: "ref",
  source: "response",
  path: ["customer_message"],
  label: "Tell the customer",
}
/** The note the agent reads. */
export const HANDOFF_NOTE: FieldDef = {
  kind: "ref",
  source: "response",
  path: ["summary"],
  label: "Note for the agent",
}
/** How soon a person should answer. */
export const HANDOFF_SLA: FieldDef = {
  kind: "duration",
  path: ["sla"],
  label: "Must be picked up within",
  help: "Then the step takes its “If nobody picks it up in time” way out (15 minutes when empty).",
}

/** Where a phone call is transferred to. */
export const HANDOFF_TRANSFER: FieldDef = {
  kind: "text",
  path: ["voice_transfer_to"],
  label: "On a phone call, transfer to",
  help: "The transfer destination’s key. The customer hears “Tell the customer” first, so it needs that text.",
  advanced: true,
}

/** The HANDOFF editor: team, reasons, the note and what the customer hears. */
export function HandoffEditor({ nodeId, config, onChange }: NodeEditorProps) {
  const env = useEditorEnv()
  const write = useNodeWriter(onChange)
  const listed = env.catalog.teams
  // The engine's list when it has one; else the teams other steps use, or a name typed by hand.
  const teams = useMemo(
    () =>
      listed.length > 0
        ? listed.map((t) => ({ value: t.name, label: t.title }))
        : knownTeams(env.spec).map((t) => ({ value: t, label: t })),
    [listed, env.spec],
  )
  const responses = Object.keys(specResponses(env.spec))

  /** Every edit: the agent's note is written from the conversation the first time. */
  const apply = (next: JsonObject) => {
    if (!env.inline || textOf(next.summary) !== "") return write(next)

    const id = newResponseId({ nodeId, path: ["summary"], taken: responses })

    write(
      { ...next, summary: id },
      {
        spec: (spec) =>
          withMessageText({ spec, responseId: id, language: "en", text: agentNote(spec) }),
      },
    )
  }

  return (
    <div className="handoff" data-testid="handoff">
      <div className="field">
        <label className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <span className="field-label">{HANDOFF_QUEUE.label}</span>
          <PickOrName
            id={`handoff-${nodeId}-queue`}
            value={textOf(config.queue)}
            options={teams}
            otherLabel={listed.length > 0 ? null : "Another team…"}
            placeholder="Name the team, e.g. Customer care"
            testId="field-queue"
            onChange={(text) => apply({ ...config, queue: textValue(text, config.queue) ?? "" })}
          />
        </label>
      </div>
      <FieldsForm
        fields={[HANDOFF_REASONS, HANDOFF_CUSTOMER, HANDOFF_NOTE, HANDOFF_SLA]}
        scope={config}
        onChange={apply}
        base={[]}
      />
      {env.inline && textOf(config.summary) === "" && (
        <Button
          variant="outline"
          size="sm"
          data-testid="handoff-note-fill"
          onClick={() => apply({ ...config })}
        >
          Write the agent’s note from the conversation
        </Button>
      )}
    </div>
  )
}
