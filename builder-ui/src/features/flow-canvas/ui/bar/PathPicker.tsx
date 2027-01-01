/**
 * The views' half of the canvas bar: "Canvas | Outline", and "Show a path ▾" with the
 * workflow's tests, the last test chat and "Pick a route". A shown path turns the button into a
 * chip with its name and a ✕ (Esc clears it too).
 */
import { CaretDownIcon, XIcon } from "@phosphor-icons/react"

import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuTrigger,
} from "@/shared/ui/dropdown-menu"

import type { CanvasViews, PathSource } from "../../model/use-canvas-views"

/** The picked path as the picker's `data-value`: "", "run", "route", "suggestion", "scenario:N". */
export function pathValue(source: PathSource | undefined): string {
  if (!source) return ""

  return source.kind === "scenario" ? `scenario:${source.index}` : source.kind
}

/** Canvas | Outline. */
export function ViewSwitch({ views }: { views: CanvasViews }) {
  return (
    <fieldset
      aria-label="View"
      className="m-0 flex h-7 min-w-0 shrink-0 items-center gap-0.5 rounded-[7px] border-0 bg-subtle p-0.5"
    >
      {(["canvas", "outline"] as const).map((mode) => (
        <button
          key={mode}
          type="button"
          aria-pressed={views.mode === mode}
          data-testid={`view-${mode}`}
          onClick={() => views.setMode(mode)}
          className={cn(
            "flex h-6 items-center rounded-[5px] border-0 bg-transparent px-2.5 py-0 text-sm leading-[18px] font-medium whitespace-nowrap text-text-secondary hover:text-text",
            "aria-pressed:bg-surface aria-pressed:text-text aria-pressed:shadow-[0_1px_2px_#10182814]",
          )}
        >
          {mode === "canvas" ? "Canvas" : "Outline"}
        </button>
      ))}
    </fieldset>
  )
}

/** "Show a path ▾", or the shown path as a chip with ✕. */
export function PathPicker({ views }: { views: CanvasViews }) {
  const value = pathValue(views.path?.source)
  const shown = views.path

  return (
    <div className="flex shrink-0 items-center">
      <DropdownMenu>
        <DropdownMenuTrigger
          data-testid="show-path"
          data-value={value}
          aria-label={shown ? `Path: ${shown.label}` : "Show a path"}
          title={shown ? shown.label : undefined}
          render={<Button variant="outline" size="sm" />}
          className={cn(
            "min-w-0",
            shown
              ? "max-w-[260px] rounded-r-none border-r-0 border-primary-border bg-primary-subtle @max-[900px]/bar:max-w-[220px]"
              : null,
          )}
        >
          {shown ? (
            <span className="min-w-0 truncate">
              <span className="font-regular text-text-tertiary">Path:</span> {shown.label}
            </span>
          ) : (
            "Show a path"
          )}
          <CaretDownIcon aria-hidden="true" className="size-3 shrink-0 text-text-tertiary" />
        </DropdownMenuTrigger>
        <DropdownMenuContent className="w-[320px]">
          <PathChoices views={views} />
        </DropdownMenuContent>
      </DropdownMenu>
      {shown ? (
        <Button
          variant="outline"
          size="icon-sm"
          data-testid="clear-path"
          aria-label="Clear path (Esc)"
          title="Clear path (Esc)"
          onClick={views.clear}
          className="rounded-l-none border-l-0 border-primary-border bg-primary-subtle text-text-tertiary hover:text-text"
        >
          <XIcon aria-hidden="true" />
        </Button>
      ) : null}
    </div>
  )
}

interface ItemInput {
  key: string
  label: string
  onClick: () => void
  disabled?: boolean
}

function PathChoices({ views }: { views: CanvasViews }) {
  const value = pathValue(views.path?.source)
  const item = ({ key, label, onClick, disabled = false }: ItemInput) => (
    <DropdownMenuItem
      key={key}
      data-value={key}
      disabled={disabled}
      onClick={onClick}
      className={cn(value === key ? "bg-primary-subtle font-medium" : null)}
    >
      <span className="truncate">{label}</span>
    </DropdownMenuItem>
  )

  return (
    <>
      <DropdownMenuGroup>
        <DropdownMenuLabel>Show a path</DropdownMenuLabel>
        {views.path?.source.kind === "suggestion"
          ? item({ key: "suggestion", label: "Suggested test", onClick: () => undefined })
          : null}
        {item({
          key: "route",
          label: "Pick a route",
          onClick: () => views.show({ kind: "route" }),
        })}
        {item({
          key: "run",
          label: views.hasRun ? "The last test chat" : "The last test chat (none yet)",
          onClick: () => views.show({ kind: "run" }),
          disabled: !views.hasRun,
        })}
      </DropdownMenuGroup>
      {views.scenarios.length > 0 ? (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuGroup>
            <DropdownMenuLabel>Tests</DropdownMenuLabel>
            {views.scenarios.map((s) =>
              item({
                key: `scenario:${s.index}`,
                label: s.title,
                onClick: () => views.show({ kind: "scenario", index: s.index }),
              }),
            )}
          </DropdownMenuGroup>
        </>
      ) : null}
      {views.path ? (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuItem onClick={views.clear}>
            Clear path
            <DropdownMenuShortcut>Esc</DropdownMenuShortcut>
          </DropdownMenuItem>
        </>
      ) : null}
    </>
  )
}
