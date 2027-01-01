import { Combobox as ComboboxPrimitive } from "@base-ui/react/combobox"
import { CaretUpDownIcon, CheckIcon } from "@phosphor-icons/react"
import * as React from "react"

import { cn } from "@/shared/lib/cn"
import { controlSurface } from "@/shared/ui/control"

/**
 * Combobox: the input is the search. Typing filters the list below it; the popup is the
 * input's width, 8px below it. Rows are 40 high (room for a 24px avatar), matched text is bold,
 * the picked row shows a cobalt check, and a row that can't be picked fades to half and says why
 * in its trailing slot.
 *
 * Usage: <Combobox items={…}> <ComboboxInput /> <ComboboxContent> <ComboboxEmpty /> <ComboboxList>…
 */
const Combobox = ComboboxPrimitive.Root
const ComboboxCollection = ComboboxPrimitive.Collection

function ComboboxInput({ className, ...props }: ComboboxPrimitive.Input.Props) {
  return (
    <ComboboxPrimitive.InputGroup
      data-slot="combobox-input-group"
      className={cn(
        "flex h-control w-full min-w-0 items-center",
        controlSurface,
        "has-[input:focus-visible]:border-primary has-[input:focus-visible]:ring-3 has-[input:focus-visible]:ring-blue-100",
        "has-[input[aria-invalid=true]]:border-danger has-[input[aria-invalid=true]]:ring-3 has-[input[aria-invalid=true]]:ring-danger-bg",
        "has-disabled:cursor-not-allowed has-disabled:border-border has-disabled:bg-subtle",
        className,
      )}
    >
      <ComboboxPrimitive.Input
        data-slot="combobox-input"
        className="h-full min-w-0 flex-1 bg-transparent pl-3 text-base leading-[18px] text-text outline-none placeholder:text-text-tertiary disabled:cursor-not-allowed disabled:text-text-tertiary"
        {...props}
      />
      <ComboboxPrimitive.Trigger
        data-slot="combobox-trigger"
        aria-label="Show options"
        className="flex h-full w-9 shrink-0 items-center justify-center text-text-tertiary outline-none disabled:cursor-not-allowed"
      >
        <CaretUpDownIcon className="size-3.5" />
      </ComboboxPrimitive.Trigger>
    </ComboboxPrimitive.InputGroup>
  )
}

/** The popup: the input's width, a 4px inset, and the same deep shadow as the popover. */
function ComboboxContent({
  className,
  children,
  side = "bottom",
  sideOffset = 8,
  align = "start",
  ...props
}: ComboboxPrimitive.Popup.Props &
  Pick<ComboboxPrimitive.Positioner.Props, "side" | "sideOffset" | "align">) {
  return (
    <ComboboxPrimitive.Portal>
      <ComboboxPrimitive.Positioner
        side={side}
        sideOffset={sideOffset}
        align={align}
        className="isolate z-50"
      >
        <ComboboxPrimitive.Popup
          data-slot="combobox-content"
          className={cn(
            "flex max-h-[min(360px,var(--available-height))] w-(--anchor-width) max-w-(--available-width) origin-(--transform-origin) flex-col rounded-md border border-border bg-popover p-1 text-popover-foreground shadow-[0_12px_32px_#1018281f] outline-hidden duration-160 ease-out data-[side=bottom]:slide-in-from-top-2 data-[side=top]:slide-in-from-bottom-2 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95",
            className,
          )}
          {...props}
        >
          {children}
        </ComboboxPrimitive.Popup>
      </ComboboxPrimitive.Positioner>
    </ComboboxPrimitive.Portal>
  )
}

function ComboboxList({ className, ...props }: ComboboxPrimitive.List.Props) {
  return (
    <ComboboxPrimitive.List
      data-slot="combobox-list"
      className={cn(
        "min-h-0 flex-1 overflow-y-auto overscroll-contain scroll-py-1 outline-none",
        className,
      )}
      {...props}
    />
  )
}

function ComboboxGroup({ className, ...props }: ComboboxPrimitive.Group.Props) {
  return (
    <ComboboxPrimitive.Group
      data-slot="combobox-group"
      className={cn("not-first:pt-0.5", className)}
      {...props}
    />
  )
}

function ComboboxGroupLabel({ className, ...props }: ComboboxPrimitive.GroupLabel.Props) {
  return (
    <ComboboxPrimitive.GroupLabel
      data-slot="combobox-group-label"
      className={cn(
        "px-2 pt-1.5 pb-1 text-xs leading-xs font-medium text-text-tertiary select-none",
        className,
      )}
      {...props}
    />
  )
}

function ComboboxItem({
  className,
  children,
  trailing,
  ...props
}: ComboboxPrimitive.Item.Props & {
  /** Grey text at the right end of the row: "2 open", or why the row can't be picked. */
  trailing?: React.ReactNode
}) {
  return (
    <ComboboxPrimitive.Item
      data-slot="combobox-item"
      className={cn(
        "relative flex h-10 cursor-default items-center gap-2.5 rounded-sm px-2 text-base leading-[18px] text-text outline-hidden select-none data-disabled:cursor-not-allowed data-disabled:opacity-50 data-highlighted:bg-subtle [&_svg]:pointer-events-none [&_svg]:shrink-0",
        className,
      )}
      {...props}
    >
      <span className="flex min-w-0 flex-1 items-center gap-2.5 truncate">{children}</span>
      {trailing !== undefined && (
        <span className="shrink-0 text-xs leading-xs text-text-tertiary">{trailing}</span>
      )}
      <ComboboxPrimitive.ItemIndicator
        render={
          <span className="flex size-3.5 shrink-0 items-center justify-center text-primary" />
        }
      >
        <CheckIcon weight="bold" className="size-3.5" />
      </ComboboxPrimitive.ItemIndicator>
    </ComboboxPrimitive.Item>
  )
}

/**
 * Shown only when nothing matches. Keep this element mounted (screen readers announce what
 * appears in it); pass the message as children, e.g. a ComboboxEmptyTitle and a hint.
 */
function ComboboxEmpty({ className, ...props }: ComboboxPrimitive.Empty.Props) {
  return (
    <ComboboxPrimitive.Empty
      data-slot="combobox-empty"
      className={cn("flex flex-col gap-1 not-empty:px-3 not-empty:py-3", className)}
      {...props}
    />
  )
}

function ComboboxEmptyTitle({ className, ...props }: React.ComponentProps<"p">) {
  return <p className={cn("text-sm leading-xs font-medium text-text", className)} {...props} />
}

function ComboboxEmptyHint({ className, ...props }: React.ComponentProps<"p">) {
  return <p className={cn("text-xs leading-xs text-text-tertiary", className)} {...props} />
}

/** Bolds the first place `query` appears in `text`, ignoring case. */
function ComboboxHighlight({ text, query }: { text: string; query: string }) {
  const needle = query.trim().toLowerCase()
  const at = needle ? text.toLowerCase().indexOf(needle) : -1

  if (at < 0) return <>{text}</>

  return (
    <>
      {text.slice(0, at)}
      <span className="font-semibold">{text.slice(at, at + needle.length)}</span>
      {text.slice(at + needle.length)}
    </>
  )
}

export {
  Combobox,
  ComboboxCollection,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxEmptyHint,
  ComboboxEmptyTitle,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxHighlight,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
}
