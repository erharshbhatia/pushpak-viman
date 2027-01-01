/**
 * The flow canvas's one-row bar: the views (Canvas |
 * Outline, Show a path), Find a step, the Stages menu, the editing tools when the canvas edits,
 * the problems count, then Display and zoom on the right. Below 900px of room "Find a step"
 * folds to its icon and Display to its icon. One row always: a row that wrapped would change the
 * canvas's room and lay the flow out again, so the bar keeps 40px.
 */
import {
  ArrowClockwiseIcon,
  ArrowCounterClockwiseIcon,
  CaretDownIcon,
  CornersOutIcon,
  MagnifyingGlassIcon,
  MinusIcon,
  PlusIcon,
  SlidersHorizontalIcon,
} from "@phosphor-icons/react"

import { cn } from "@/shared/lib/cn"
import { shortcutKeys } from "@/shared/lib/shortcut-keys"
import { Button } from "@/shared/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuTrigger,
} from "@/shared/ui/dropdown-menu"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/shared/ui/input-group"

import type {
  BarDisplay,
  BarEditing,
  BarLayout,
  BarSearch,
  BarStages,
  BarZoom,
  CanvasBarProps,
} from "../../model/canvas-bar"
import type { CanvasViews } from "../../model/use-canvas-views"
import { PathPicker, ViewSwitch } from "./PathPicker"

const LAYOUTS = ["auto", "line"] as const satisfies readonly BarLayout[]

/** The flow canvas's one-row bar: views, search, stages, editing, problems, display and zoom. */
export function CanvasBar({
  views,
  search,
  editing,
  stages,
  problems,
  display,
  zoom,
}: CanvasBarProps) {
  return (
    <div className="flow-toolbar @container/bar flex h-11 flex-none items-center gap-2 overflow-hidden border-b border-border bg-surface pr-2 pl-3 font-sans whitespace-nowrap text-text [--wb-font-family:var(--font-sans)]">
      {views ? <ViewSwitch views={views} /> : null}
      <FindStep search={search} />
      {views ? <PathPicker views={views} /> : null}
      {stages || views?.hasStages ? <StagesMenu stages={stages} views={views} /> : null}
      {editing ? <EditTools editing={editing} /> : null}
      {problems ? (
        <Button
          variant="outline"
          size="sm"
          data-testid="flow-problems"
          onClick={problems.onClick}
          title={problems.title}
          className="border-warning-border bg-warning-bg text-warning-text hover:border-warning hover:bg-warning-bg"
        >
          {problems.words}
        </Button>
      ) : null}
      <span className="min-w-2 flex-1" />
      <DisplayMenu display={display} views={views} />
      <span aria-hidden="true" className="h-5 w-px shrink-0 bg-border" />
      <ZoomControls zoom={zoom} />
    </div>
  )
}

/** The search box; at a narrow bar only its icon shows until it is used. */
function FindStep({ search }: { search: BarSearch }) {
  return (
    <InputGroup
      className={cn(
        "h-control-sm w-[220px] min-w-control-sm shrink transition-[width] duration-120 ease-out",
        "@max-[900px]/bar:w-control-sm @max-[900px]/bar:focus-within:w-[180px] @max-[900px]/bar:has-[input:not(:placeholder-shown)]:w-[180px]",
      )}
    >
      <InputGroupAddon>
        <MagnifyingGlassIcon aria-hidden="true" />
      </InputGroupAddon>
      <InputGroupInput
        ref={search.ref}
        type="search"
        placeholder="Find a step…"
        aria-label="Find a step"
        title="Find a step (Ctrl/⌘ F)"
        data-testid="flow-search"
        value={search.query}
        onChange={(event) => search.onQuery(event.target.value)}
        onKeyDown={search.onKeyDown}
        className="[&::-webkit-search-cancel-button]:hidden"
      />
      {search.count ? (
        <span
          data-testid="flow-search-count"
          className="shrink-0 text-xs leading-xs text-text-tertiary tabular-nums"
        >
          {search.count}
        </span>
      ) : (
        <kbd className="shrink-0 rounded-xs border border-border px-1 font-sans text-[10px] leading-[14px] text-text-tertiary @max-[900px]/bar:hidden">
          {shortcutKeys("F")}
        </kbd>
      )}
    </InputGroup>
  )
}

/** Collapse all, Expand all, Open stages on the path, and Re-suggest stages while editing. */
function StagesMenu({ stages, views }: { stages: BarStages | null; views: CanvasViews | null }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        data-testid="flow-stages-menu"
        render={<Button variant="ghost" size="sm" />}
      >
        Stages
        <CaretDownIcon aria-hidden="true" className="size-3 text-text-tertiary" />
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-[260px]">
        {stages ? (
          <DropdownMenuGroup>
            <DropdownMenuItem
              data-testid="flow-collapse-all"
              disabled={stages.allCollapsed}
              onClick={stages.collapseAll}
              title="Collapse every stage into one card"
            >
              Collapse all
            </DropdownMenuItem>
            <DropdownMenuItem
              data-testid="flow-expand-all"
              disabled={stages.allOpen}
              onClick={stages.expandAll}
              title="Open every stage"
            >
              Expand all
            </DropdownMenuItem>
            {stages.resuggest ? (
              <DropdownMenuItem
                data-testid="flow-resuggest"
                disabled={!stages.resuggest.enabled}
                onClick={stages.resuggest.run}
                title="Forget the stages as you changed them and suggest them again"
              >
                Re-suggest stages
              </DropdownMenuItem>
            ) : null}
          </DropdownMenuGroup>
        ) : null}
        {stages && views?.hasStages ? <DropdownMenuSeparator /> : null}
        {views?.hasStages ? (
          <DropdownMenuCheckboxItem
            data-testid="open-stages-on-path"
            checked={views.openStages}
            onCheckedChange={views.setOpenStages}
            title="When a path is shown, open the collapsed stages it passes through"
          >
            Open stages on the path
          </DropdownMenuCheckboxItem>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Undo, Redo, Tidy up and, with a step selected, Duplicate ▾. */
function EditTools({ editing }: { editing: BarEditing }) {
  return (
    <>
      <span aria-hidden="true" className="h-5 w-px shrink-0 bg-border" />
      <Button
        variant="ghost"
        size="icon-sm"
        data-testid="flow-undo"
        aria-label="Undo"
        title="Undo (Ctrl/⌘ Z)"
        disabled={!editing.canUndo}
        onClick={editing.undo}
      >
        <ArrowCounterClockwiseIcon aria-hidden="true" />
      </Button>
      <Button
        variant="ghost"
        size="icon-sm"
        data-testid="flow-redo"
        aria-label="Redo"
        title="Redo (Shift Ctrl/⌘ Z)"
        disabled={!editing.canRedo}
        onClick={editing.redo}
      >
        <ArrowClockwiseIcon aria-hidden="true" />
      </Button>
      <Button
        variant="ghost"
        size="sm"
        data-testid="flow-tidy"
        disabled={!editing.canTidy}
        onClick={editing.tidy}
        title="Forget where steps were placed and lay the whole flow out again"
      >
        Tidy up
      </Button>
      {editing.duplicate ? (
        <DropdownMenu>
          <DropdownMenuTrigger
            data-testid="flow-duplicate-menu"
            render={<Button variant="ghost" size="sm" />}
          >
            Duplicate
            <CaretDownIcon aria-hidden="true" className="size-3 text-text-tertiary" />
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-[280px]">
            <DropdownMenuItem
              data-testid="flow-duplicate"
              onClick={editing.duplicate.step}
              title="Duplicate the selected step (Ctrl/⌘ D)"
            >
              This step
              <DropdownMenuShortcut>{shortcutKeys("D")}</DropdownMenuShortcut>
            </DropdownMenuItem>
            <DropdownMenuItem
              data-testid="flow-duplicate-branch"
              onClick={editing.duplicate.branch}
              title="Copy the selected step and everything only it leads to (also: right-click a step)"
            >
              This step and its branch
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
    </>
  )
}

/** Coverage, Show all exits, the layout, Layout numbers (development). */
function DisplayMenu({ display, views }: { display: BarDisplay; views: CanvasViews | null }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        data-testid="flow-display"
        aria-label="Display"
        title="Display"
        render={<Button variant="ghost" size="sm" />}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-3.5 text-text-secondary" />
        <span className="@max-[900px]/bar:hidden">Display</span>
        <CaretDownIcon aria-hidden="true" className="size-3 text-text-tertiary" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-[260px]">
        <DropdownMenuGroup>
          {views ? (
            <DropdownMenuCheckboxItem checked={views.coverage} onCheckedChange={views.setCoverage}>
              Coverage
            </DropdownMenuCheckboxItem>
          ) : null}
          <DropdownMenuCheckboxItem checked={display.showAll} onCheckedChange={display.setShowAll}>
            Show all exits
          </DropdownMenuCheckboxItem>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuLabel>Layout</DropdownMenuLabel>
          <DropdownMenuRadioGroup
            value={display.layout}
            onValueChange={(value: unknown) => {
              const next = LAYOUTS.find((l) => l === value)

              if (next) display.setLayout(next)
            }}
          >
            <DropdownMenuRadioItem
              value="auto"
              disabled={display.layoutFixed}
              title={display.layoutFixed ? FIXED : undefined}
            >
              {display.byStage ? "Rows by stage" : "Rows (fit the screen)"}
            </DropdownMenuRadioItem>
            <DropdownMenuRadioItem
              value="line"
              disabled={display.layoutFixed}
              title={display.layoutFixed ? FIXED : undefined}
            >
              One line
            </DropdownMenuRadioItem>
          </DropdownMenuRadioGroup>
          {display.numbers ? (
            <DropdownMenuCheckboxItem
              checked={display.numbers.on}
              onCheckedChange={display.numbers.set}
            >
              Layout numbers
            </DropdownMenuCheckboxItem>
          ) : null}
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

const FIXED = "Steps are placed by hand: Tidy up lays the flow out again"

/** Fit, zoom out, the zoom (click: actual size), zoom in. */
function ZoomControls({ zoom }: { zoom: BarZoom }) {
  return (
    <div className="flex shrink-0 items-center gap-0.5">
      <Button
        variant="ghost"
        size="icon-sm"
        data-testid="flow-fit"
        aria-label="Fit"
        title="Fit the whole flow"
        onClick={zoom.fit}
      >
        <CornersOutIcon aria-hidden="true" />
      </Button>
      <Button variant="ghost" size="icon-sm" aria-label="Zoom out" onClick={zoom.zoomOut}>
        <MinusIcon aria-hidden="true" />
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className="tabular-nums"
        data-testid="flow-zoom"
        title="Actual size (100%)"
        onClick={zoom.actualSize}
      >
        {zoom.percent}%
      </Button>
      <Button variant="ghost" size="icon-sm" aria-label="Zoom in" onClick={zoom.zoomIn}>
        <PlusIcon aria-hidden="true" />
      </Button>
    </div>
  )
}
