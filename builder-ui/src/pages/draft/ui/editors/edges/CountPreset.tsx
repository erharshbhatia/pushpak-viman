/**
 * "Or split by how many items a list has": offered while a split has
 * no conditions yet. Picking a list (in words, from what is saved before the step) and "Make
 * the routes" fills in "exactly 1"; "Otherwise" covers none or several. The
 * author then only picks where each goes.
 */
import { useState } from "react"

import { Button } from "@/shared/ui/button"

import { countableFields, countRangeConditions } from "../../../model/editors/edges/count-ranges"
import { useWordedScope } from "../../../model/editors/scope"
import { FieldPicker } from "../../conditions/FieldPicker"

/** Picks a list and makes routes by its size: exactly one item, otherwise the rest. */
export function CountPreset({ onPick }: { onPick: (conditions: string[]) => void }) {
  const lists = countableFields(useWordedScope())
  const [path, setPath] = useState("")

  if (lists.length === 0) return null

  return (
    <div
      className="branch-count-preset flex flex-wrap items-center gap-x-2 gap-y-1.5"
      data-testid="branch-count-preset"
    >
      <span className="text-xs leading-xs text-text-tertiary">Or split by how many items</span>
      <FieldPicker
        value={path}
        fields={lists}
        label="list to count"
        testId="branch-count-field"
        placeholder="— pick a list —"
        onChange={setPath}
      />
      <span className="text-xs leading-xs text-text-tertiary">has: exactly 1 / otherwise</span>
      <Button
        variant="outline"
        size="sm"
        data-testid="branch-count-make"
        disabled={path === ""}
        onClick={() => onPick(countRangeConditions(path))}
      >
        Make the routes
      </Button>
    </div>
  )
}
