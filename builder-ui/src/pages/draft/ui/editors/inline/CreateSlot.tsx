/**
 * Inline slot create: under a `save_as` or a SET key that names an
 * undeclared slot, "+ create slot 'x'" declares it in `context` with the type inferred from
 * the node (the tool's output, the subgraph's outputs, the EXTRACT schema, the CHOOSE item,
 * the COLLECT slot type, the policy's outputs, a SET value's type) and the source its kind
 * implies; a type built from outputs is declared under `types` too.
 */
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { useEditorEnv } from "../../../model/editors/env"
import { useInlineActions } from "../../../model/editors/inline/actions"
import { inferSlot, withSlot } from "../../../model/editors/inline/model"

const SLOT_PATH = /^ctx\.([a-z_][a-zA-Z0-9_]*)$/

/** Offers to declare a ctx slot a field names but the document does not have yet. */
export function CreateSlot({
  target,
  scope,
  value,
  testId,
}: {
  /** The `ctx.<slot>` the field names. */
  target: string
  /** The object holding the field (the node config, or a FETCH call). */
  scope: JsonObject
  /** SET: the value expression saved into the slot. */
  value?: JsonValue
  testId: string
}) {
  const env = useEditorEnv()
  const inline = useInlineActions()
  const slot = SLOT_PATH.exec(target.trim())?.[1]

  if (!inline || !slot) return null

  const proposal = inferSlot(slot, {
    nodeType: env.nodeType,
    config: scope,
    scope,
    value,
    spec: env.spec,
    catalog: env.catalog,
  })
  const created = Object.keys(proposal.newTypes).map((name) => `local.${name}`)

  return (
    <div className="inline-slot">
      <Button
        variant="outline"
        size="sm"
        data-testid={`${testId}-create-slot`}
        title={
          proposal.from
            ? `type from ${proposal.from}`
            : "type not known here: string (change it in Settings)"
        }
        onClick={() => inline.editSpec((spec) => withSlot(spec, proposal))}
      >
        ＋ create slot &apos;{slot}&apos;
      </Button>{" "}
      <span
        className="text-xs leading-xs text-text-tertiary"
        data-testid={`${testId}-slot-proposal`}
      >
        {proposal.type} · {proposal.source}
        {proposal.from ? ` (from ${proposal.from})` : ""}
        {created.length > 0 ? `; declares ${created.join(", ")}` : ""}
      </span>
    </div>
  )
}
