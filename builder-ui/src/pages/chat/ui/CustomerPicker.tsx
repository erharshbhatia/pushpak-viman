/** Who a chat runs as: a described customer by name and what is going on, never by key. */
import { useId } from "react"

import { customerText, type DescribedCustomer } from "@/entities/scenario"
import { Checkbox } from "@/shared/ui/checkbox"
import { Label } from "@/shared/ui/label"
import { OptionSelect } from "@/shared/ui/option-select"

import { fieldLabel } from "./preview/setup-look"

/** The customer picker of a test chat's setup and of a live web chat. */
export function CustomerPicker({
  label,
  customers,
  value,
  onChange,
  other,
  showAll,
}: {
  label: string
  customers: readonly DescribedCustomer[]
  /** The picked customer's key; "" for the `other` choice. */
  value: string
  onChange: (key: string) => void
  /** The choice that is no described customer, when there is one. */
  other?: string
  /** "Show all customers", when the list leaves some out. */
  showAll?: { checked: boolean; onChange: (checked: boolean) => void }
}) {
  const id = useId()

  return (
    <div className="flex min-w-[320px] flex-[3] flex-col gap-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label htmlFor={id} className={fieldLabel}>
          {label}
        </label>
        {showAll && (
          <Label className="inline-flex items-center gap-2 leading-[18px] font-regular text-gray-700">
            <Checkbox
              aria-label="Show all customers"
              checked={showAll.checked}
              onCheckedChange={(checked) => showAll.onChange(checked)}
            />
            Show all customers
          </Label>
        )}
      </div>
      <OptionSelect
        id={id}
        aria-label={label}
        className="font-regular"
        value={value}
        options={[
          ...(other === undefined ? [] : [{ value: "", label: other }]),
          ...customers.map((c) => ({ value: c.key, label: customerText(c) })),
        ]}
        onValueChange={onChange}
      />
    </div>
  )
}
