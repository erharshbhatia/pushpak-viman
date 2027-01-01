/**
 * Pick an action by what it does: a search box
 * over the catalog's titles, descriptions and groups, with a grouped list ("GPU Cloud · Operations" →
 * "Open a support ticket", its description under it). Only a listed action can be picked:
 * typing searches and never becomes the stored value, so a typo can't create a fake tool. The
 * box shows the picked action's title when it is not being searched.
 */
import { useMemo, useState } from "react"

import {
  Combobox,
  ComboboxCollection,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxHighlight,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
} from "@/shared/ui/combobox"

import { searchChoices, type ToolChoice } from "../../../model/editors/widgets/tool-choices"

/** One group of the list ("GPU Cloud · Operations") and its actions, in the list's order. */
interface ToolGroup {
  value: string
  items: ToolChoice[]
}

/** Picks a tool from the catalog, searchable and grouped by system. */
export function ToolPicker({
  id,
  value,
  choices,
  onPick,
  testId,
  ariaLabel,
}: {
  id?: string | undefined
  value: string
  choices: readonly ToolChoice[]
  onPick: (value: string) => void
  testId: string
  ariaLabel?: string
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const selected = choices.find((c) => c.value === value) ?? null
  const groups = useMemo<ToolGroup[]>(
    () => searchChoices(choices, "").map((g) => ({ value: g.group, items: g.choices })),
    [choices],
  )
  const searching = open ? query : ""

  return (
    <div className="tool-picker">
      <Combobox
        items={groups}
        value={selected}
        open={open}
        autoHighlight
        itemToStringLabel={(choice: ToolChoice) => choice.title}
        isItemEqualToValue={(a: ToolChoice, b: ToolChoice) => a.value === b.value}
        filter={(choice: ToolChoice, typed: string) => searchChoices([choice], typed).length > 0}
        onOpenChange={setOpen}
        onInputValueChange={setQuery}
        onValueChange={(next: ToolChoice | null) => {
          if (next && next.value !== value) onPick(next.value)
        }}
      >
        <ComboboxInput
          id={id}
          aria-label={ariaLabel}
          autoComplete="off"
          spellCheck={false}
          placeholder={open ? "Search, e.g. open ticket" : "Pick what to do…"}
          data-testid={testId}
          data-value={value}
          onKeyDown={(e) => {
            // Close the list, not the panel around it.
            if (e.key === "Escape" && open) e.stopPropagation()
          }}
        />
        <ComboboxContent className="min-w-[320px]">
          <ComboboxEmpty>{searching ? `No action matches “${searching}”.` : null}</ComboboxEmpty>
          <ComboboxList data-testid={`${testId}-options`}>
            {(group: ToolGroup) => (
              <ComboboxGroup key={group.value} items={group.items}>
                <ComboboxGroupLabel>{group.value}</ComboboxGroupLabel>
                <ComboboxCollection>
                  {(choice: ToolChoice) => (
                    <ComboboxItem
                      key={choice.value}
                      value={choice}
                      className="h-auto min-h-10 py-1.5"
                      data-testid={`${testId}-option`}
                    >
                      <span className="flex min-w-0 flex-col">
                        <span className="truncate">
                          <ComboboxHighlight text={choice.title} query={searching} />
                        </span>
                        {choice.description ? (
                          <span className="truncate text-xs leading-xs text-text-tertiary">
                            {choice.description}
                          </span>
                        ) : null}
                      </span>
                    </ComboboxItem>
                  )}
                </ComboboxCollection>
              </ComboboxGroup>
            )}
          </ComboboxList>
        </ComboboxContent>
      </Combobox>
    </div>
  )
}
