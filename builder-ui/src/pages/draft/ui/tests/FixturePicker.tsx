import type { ScenarioFixture } from "@/entities/scenario"
import { asObject } from "@/shared/lib/json"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { Label } from "@/shared/ui/label"

import type { Choice } from "../../model/tests/words"
import { JsonField } from "./JsonField"
import { PickSelect } from "./pickers"

/** No stored customers: one shared empty list, the same value every render. */
const NO_STRINGS: readonly string[] = []

/** Picks a test's customer: a stored or built-in one, or a base with changes. */
export function FixturePicker({
  value,
  options,
  onChange,
  storedIds = NO_STRINGS,
  typed = options.length === 0,
}: {
  value: ScenarioFixture | null
  options: readonly Choice[]
  onChange: (value: ScenarioFixture | null) => void
  storedIds?: readonly string[]
  /** The server lists no customers (test chats are not set up): the id is typed. */
  typed?: boolean
}) {
  const base = pickedBase(value)
  const patched = value !== null && typeof value !== "string" && "patch" in value
  const chosen = (id: string): ScenarioFixture | null => {
    if (!id) return null

    return storedIds.includes(id) ? { ref: id } : id
  }
  const pick = (id: string) => {
    if (!id) {
      onChange(null)

      return
    }

    onChange(patched ? { base: id, patch: value.patch } : chosen(id))
  }

  return (
    <div className="grid grid-cols-[minmax(0,360px)_1fr] items-end gap-x-4 gap-y-3">
      <Label className="flex-col items-stretch gap-1.5">
        Test customer{" "}
        {typed ? (
          <Input
            className="font-regular"
            aria-label="fixture"
            value={base}
            onChange={(event) => pick(event.target.value)}
          />
        ) : (
          <PickSelect
            ariaLabel="fixture"
            empty="— none —"
            value={base}
            options={options}
            onChange={pick}
          />
        )}
      </Label>
      <Label className="h-control items-center gap-2 font-regular">
        <Checkbox
          checked={patched}
          disabled={!base}
          onCheckedChange={(checked) => onChange(checked ? { base, patch: {} } : chosen(base))}
        />{" "}
        Start from this customer and change…
      </Label>
      {patched && (
        <JsonField
          className="col-span-full"
          key={base}
          ariaLabel="Customer changes"
          value={value.patch}
          onChange={(patch) => {
            if (patch !== null && typeof patch === "object" && !Array.isArray(patch))
              onChange({ base, patch: asObject(patch) })
          }}
        />
      )}
    </div>
  )
}

/** The customer a fixture value starts from: its id, its stored ref, or its base. */
function pickedBase(value: ScenarioFixture | null): string {
  if (typeof value === "string") return value

  if (value && "ref" in value) return value.ref

  return value?.base ?? ""
}
