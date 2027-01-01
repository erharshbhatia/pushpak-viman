/**
 * "Insert detail ▾": the customer details a message can
 * use, by friendly name and grouped, with a search box; a coded value can be inserted "in
 * words". "Remember something new…" names a detail that nothing saves yet: it is declared on
 * the spot (no "Settings → Context" detour) and inserted, and the step that should fill it can
 * save into it later. Replaces the template filter names of the old editor.
 */
import { useMemo, useState } from "react"

import { GROUP_TITLES, type DetailGroup, type DetailItem } from "@/entities/flow"
import { focusOnMount } from "@/shared/lib/focus-on-mount"
import { Button } from "@/shared/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/shared/ui/dropdown-menu"
import { Input } from "@/shared/ui/input"

/** The details that can be added and what to do with the one picked. */
export interface InsertMenuProps {
  items: readonly DetailItem[]
  onInsert: (source: string) => void
  /** Declare a new detail named `name`; resolves the template piece to insert. Absent: not offered. */
  onRemember?: ((name: string) => string | null) | undefined
  testId?: string
}

const ORDER: readonly DetailGroup[] = ["option", "saved", "customer", "time", "settings"]

/** A searchable menu of details to add to a message. */
export function InsertMenu({
  items,
  onInsert,
  onRemember,
  testId = "insert-detail",
}: InsertMenuProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [naming, setNaming] = useState<string | null>(null)
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()

    return q ? items.filter((i) => i.name.toLowerCase().includes(q)) : items
  }, [items, query])

  const close = () => {
    setOpen(false)
    setQuery("")
    setNaming(null)
  }
  const pick = (source: string) => {
    close()
    // The menu focuses the clicked item as it handles the click; insert after that, so the
    // caret lands in the message right after the new detail. A microtask, not a timer: a key
    // pressed before a timer fires would be typed into nothing and lost.
    queueMicrotask(() => onInsert(source))
  }
  const remember = () => {
    const name = (naming ?? "").trim()

    if (!name || !onRemember) return

    const source = onRemember(name)

    if (source) pick(source)
  }

  return (
    <span className="insert-menu" data-testid={testId}>
      <DropdownMenu
        open={open}
        modal={false}
        onOpenChange={(next) => (next ? setOpen(true) : close())}
      >
        <DropdownMenuTrigger
          render={<Button variant="outline" size="sm" />}
          data-testid={`${testId}-open`}
          // Keep the caret in the message box while the menu opens.
          onMouseDown={(e) => e.preventDefault()}
        >
          Insert detail ▾
        </DropdownMenuTrigger>
        {/* Closing leaves the caret where the insert put it (in the message box). */}
        <DropdownMenuContent
          className="max-h-[320px] w-[280px]"
          finalFocus={false}
          // While it fades out the menu must not take the focus back: the next words typed would
          // go to its item, and every space would insert the detail again.
          inert={!open}
          aria-label="Insert a detail"
          data-testid={`${testId}-menu`}
        >
          {items.length > 6 && (
            <Input
              className="mb-2 font-regular"
              placeholder="Find a detail…"
              aria-label="Find a detail"
              ref={focusOnMount}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                // The menu reads typed letters as a jump to an item: keep them in the box.
                if (e.key === "Escape") close()
                else e.stopPropagation()
              }}
            />
          )}
          {ORDER.map((group) => {
            const inGroup = shown.filter((i) => i.group === group)

            if (inGroup.length === 0) return null

            return (
              <DropdownMenuGroup key={group}>
                <DropdownMenuLabel>{GROUP_TITLES[group]}</DropdownMenuLabel>
                {inGroup.map((item) => (
                  <DropdownMenuItem
                    key={`${item.path}:${item.source}`}
                    data-testid={`${testId}-item`}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => pick(item.source)}
                  >
                    {item.name}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuGroup>
            )
          })}
          {shown.length === 0 && (
            <div className="px-2.5 py-1.5 text-xs leading-xs text-text-tertiary">
              Nothing saved by that name yet.
            </div>
          )}
          {onRemember &&
            (naming === null ? (
              <DropdownMenuItem
                className="mt-2 text-primary"
                closeOnClick={false}
                data-testid={`${testId}-remember`}
                onClick={() => setNaming(query)}
              >
                + Remember something new…
              </DropdownMenuItem>
            ) : (
              <div className="mt-2 flex gap-1">
                <Input
                  className="min-w-0 flex-1 font-regular"
                  aria-label="Name of the new detail"
                  placeholder="e.g. Preferred time"
                  ref={focusOnMount}
                  value={naming}
                  data-testid={`${testId}-remember-name`}
                  onChange={(e) => setNaming(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault()
                      remember()
                    }

                    if (e.key === "Escape") close()
                    else e.stopPropagation()
                  }}
                />
                <Button
                  variant="outline"
                  disabled={naming.trim() === ""}
                  data-testid={`${testId}-remember-add`}
                  onClick={remember}
                >
                  Add
                </Button>
              </div>
            ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </span>
  )
}
