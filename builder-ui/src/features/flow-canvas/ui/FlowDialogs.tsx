/**
 * The small questions the flow canvas asks while editing:
 * which way out a new line is for, what to do when that way out already goes somewhere
 * ("replace" or "add a condition", never a silent second target), and "What happens next?" (a
 * kind of step, or the shared ending). Each opens at the pointer, focuses its first choice once
 * open (the menu's own focus step runs first) and closes on Escape; a press elsewhere leaves it
 * open.
 */
import { XIcon } from "@phosphor-icons/react"
import { useRef, useState, type ReactNode, type RefObject } from "react"

import type { Point } from "@/entities/flow"
import { Button } from "@/shared/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
} from "@/shared/ui/dropdown-menu"
import { Popover, PopoverContent } from "@/shared/ui/popover"

import type { ExitChoice, TypeChoice } from "../model/exit-choices"

interface CloseDetails {
  reason: string
}

/** Only Escape closes a question; picks and the close button close it themselves. */
function onEscape(close: () => void) {
  return (open: boolean, details: CloseDetails) => {
    if (!open && details.reason === "escape-key") close()
  }
}

/** The canvas point a question opens at: just above and left of the pointer, inside the canvas. */
function CanvasPoint({ at, ref }: { at: Point; ref: RefObject<HTMLSpanElement | null> }) {
  return (
    <span
      ref={ref}
      aria-hidden="true"
      className="pointer-events-none absolute size-0"
      style={{ left: Math.max(8, at.x - 20), top: Math.max(8, at.y - 10) }}
    />
  )
}

/** A question's heading with its close button, inside the menu's group. */
function MenuHead({ title, onCancel }: { title: string; onCancel: () => void }) {
  return (
    <div className="flex items-center justify-between gap-1.5">
      <DropdownMenuLabel>{title}</DropdownMenuLabel>
      <Button variant="ghost" size="icon-xs" aria-label="Close" onClick={onCancel}>
        <XIcon aria-hidden="true" />
      </Button>
    </div>
  )
}

/** Where a pointer menu opens, what it is called, and the item that takes the focus. */
interface PointerMenuProps {
  at: Point
  label: string
  testId: string
  /** The item focused once the menu is open. */
  first: RefObject<HTMLDivElement | null>
  onCancel: () => void
  children: ReactNode
}

/** A menu opened at the pointer: focuses `first` once open, closes on Escape only. */
function PointerMenu({ at, label, testId, first, onCancel, children }: PointerMenuProps) {
  const spot = useRef<HTMLSpanElement>(null)

  return (
    <DropdownMenu
      open
      modal={false}
      onOpenChange={onEscape(onCancel)}
      onOpenChangeComplete={(open) => {
        if (open) first.current?.focus()
      }}
    >
      <CanvasPoint at={at} ref={spot} />
      <DropdownMenuContent
        anchor={spot}
        sideOffset={0}
        finalFocus={false}
        aria-label={label}
        data-testid={testId}
      >
        {children}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** The step a new line leaves, its ways out, and what picking one does. */
interface ExitPickerProps {
  at: Point
  stepName: string
  /** The usual ways out; `more` adds every other one the step may take. */
  choices: readonly ExitChoice[]
  more: readonly ExitChoice[]
  nameOf: (stepId: string) => string
  onPick: (label: string) => void
  onCancel: () => void
}

/** "Which way out of …?": the way out a new line (or a branch's copy) is for. */
export function ExitPicker({
  at,
  stepName,
  choices,
  more,
  nameOf,
  onPick,
  onCancel,
}: ExitPickerProps) {
  const [all, setAll] = useState(false)
  const first = useRef<HTMLDivElement>(null)

  const shown = all ? more : choices
  const hidden = more.length > choices.length && !all

  return (
    <PointerMenu
      at={at}
      label="Which way out?"
      testId="exit-picker"
      first={first}
      onCancel={onCancel}
    >
      <DropdownMenuGroup>
        <MenuHead title={`Which way out of ${stepName}?`} onCancel={onCancel} />
        {shown.map((c, i) => (
          <DropdownMenuItem
            key={c.label}
            ref={i === 0 ? first : undefined}
            data-testid={`exit-choice-${c.label}`}
            onClick={() => onPick(c.label)}
          >
            {c.words}
            {c.target ? (
              <span className="text-text-tertiary">· now → {nameOf(c.target)}</span>
            ) : null}
          </DropdownMenuItem>
        ))}
        {hidden ? (
          <DropdownMenuItem
            closeOnClick={false}
            data-testid="exit-choice-more"
            onClick={() => setAll(true)}
          >
            More ways out…
          </DropdownMenuItem>
        ) : null}
      </DropdownMenuGroup>
    </PointerMenu>
  )
}

/** Where the note opens, what it says, and how it closes. */
interface FlowNoteProps {
  at: Point
  text: string
  onClose: () => void
}

/**
 * A short note after an edit that needs the author's next move (e.g. a copy with no way in
 * yet).
 */
export function FlowNote({ at, text, onClose }: FlowNoteProps) {
  const spot = useRef<HTMLSpanElement>(null)
  const ok = useRef<HTMLButtonElement>(null)

  return (
    <Popover open onOpenChange={onEscape(onClose)}>
      <CanvasPoint at={at} ref={spot} />
      <PopoverContent
        anchor={spot}
        sideOffset={0}
        initialFocus={ok}
        finalFocus={false}
        data-testid="flow-note"
      >
        <p>{text}</p>
        <Button variant="outline" size="sm" ref={ok} className="self-start" onClick={onClose}>
          OK
        </Button>
      </PopoverContent>
    </Popover>
  )
}

/** Where the step's menu opens, the step's name, and its actions. */
interface StepMenuProps {
  at: Point
  stepName: string
  onDuplicateBranch: () => void
  onCancel: () => void
}

/** A step's right-click menu. */
export function StepMenu({ at, stepName, onDuplicateBranch, onCancel }: StepMenuProps) {
  const first = useRef<HTMLDivElement>(null)

  return (
    <PointerMenu at={at} label={stepName} testId="step-menu" first={first} onCancel={onCancel}>
      <DropdownMenuGroup>
        <MenuHead title={stepName} onCancel={onCancel} />
        <DropdownMenuItem
          ref={first}
          data-testid="step-menu-duplicate-branch"
          title="Copy this step and everything only it leads to"
          onClick={onDuplicateBranch}
        >
          Duplicate this branch
        </DropdownMenuItem>
      </DropdownMenuGroup>
    </PointerMenu>
  )
}

/** The steps involved (by name) and the two ways to settle it. */
interface ConnectChoiceProps {
  at: Point
  /** Names, never ids. */
  source: string
  current: string
  target: string
  onReplace: () => void
  onCondition: () => void
  onCancel: () => void
}

/** A way out that already goes somewhere: replace its target, or add a condition to choose. */
export function ConnectChoice({
  at,
  source,
  current,
  target,
  onReplace,
  onCondition,
  onCancel,
}: ConnectChoiceProps) {
  const first = useRef<HTMLDivElement>(null)

  return (
    <PointerMenu
      at={at}
      label="This way out is already connected"
      testId="connect-choice"
      first={first}
      onCancel={onCancel}
    >
      <p className="max-w-72 px-2.5 pt-1.5 pb-2 text-sm leading-sm text-text">
        <strong>{source}</strong> already goes to <strong>{current}</strong> this way. What should
        happen with <strong>{target}</strong>?
      </p>
      <DropdownMenuItem ref={first} data-testid="connect-replace" onClick={onReplace}>
        Replace: go to {target} instead
      </DropdownMenuItem>
      <DropdownMenuItem data-testid="connect-condition" onClick={onCondition}>
        Add a condition to choose between them
      </DropdownMenuItem>
      <DropdownMenuItem data-testid="connect-cancel" onClick={onCancel}>
        Cancel
      </DropdownMenuItem>
    </PointerMenu>
  )
}

/** The kinds of step offered by group, and what picking one (or the ending) does. */
interface NextStepPickerProps {
  at: Point
  groups: readonly [string, TypeChoice[]][]
  onPick: (type: string) => void
  /** "End the conversation": the line goes to the shared ending (main workflows only). */
  onEnd?: () => void
  onCancel: () => void
}

/** "What happens next?": a kind of step for a new line, grouped as in the palette. */
export function NextStepPicker({ at, groups, onPick, onEnd, onCancel }: NextStepPickerProps) {
  const first = useRef<HTMLDivElement>(null)

  return (
    <PointerMenu
      at={at}
      label="What happens next?"
      testId="next-step-picker"
      first={first}
      onCancel={onCancel}
    >
      <DropdownMenuGroup>
        <MenuHead title="What happens next?" onCancel={onCancel} />
      </DropdownMenuGroup>
      <DropdownMenuSeparator />
      {groups.map(([group, items], gi) => (
        <DropdownMenuGroup key={group}>
          <DropdownMenuLabel>{group}</DropdownMenuLabel>
          {items.map((item, i) => (
            <DropdownMenuItem
              key={item.type}
              ref={gi === 0 && i === 0 ? first : undefined}
              data-testid={`next-step-${item.type}`}
              title={item.purpose}
              onClick={() => onPick(item.type)}
            >
              {item.title}
            </DropdownMenuItem>
          ))}
        </DropdownMenuGroup>
      ))}
      {onEnd ? (
        <DropdownMenuGroup>
          <DropdownMenuLabel>Or</DropdownMenuLabel>
          <DropdownMenuItem data-testid="next-step-end" onClick={onEnd}>
            End the conversation
          </DropdownMenuItem>
        </DropdownMenuGroup>
      ) : null}
    </PointerMenu>
  )
}
