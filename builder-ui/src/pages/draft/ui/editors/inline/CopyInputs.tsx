/**
 * Interface inputs → context: a subgraph reads its inputs as `input.x`, and most
 * keep them as `ctx.x`. For each interface input with no slot of the same name, "declare as
 * context slot + copy from input" adds the slot (the input's type) and `ctx.x: input.x` to the
 * start SET (adding one before the entry when the entry is not a SET). Settings → Interface.
 */
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { uncopiedInputs, withInputCopied } from "../../../model/editors/inline/model"

/** Offers to copy the flow's interface inputs into context slots. */
export function CopyInputs({
  spec,
  onChange,
}: {
  spec: JsonObject
  onChange: (spec: JsonObject) => void
}) {
  const names = uncopiedInputs(spec)

  if (names.length === 0) return null

  return (
    <div className="settings-help" data-testid="copy-inputs">
      Inputs are read as <code>input.x</code>; to keep one as <code>ctx.x</code>:{" "}
      {names.map((name) => (
        <Button
          variant="outline"
          size="sm"
          key={name}
          data-testid={`copy-input-${name}`}
          onClick={() => onChange(withInputCopied(spec, name))}
        >
          declare {name} as context slot + copy from input
        </Button>
      ))}
    </div>
  )
}
