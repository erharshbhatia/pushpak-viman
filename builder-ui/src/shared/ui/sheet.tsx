import { Dialog as SheetPrimitive } from "@base-ui/react/dialog"
import { XIcon } from "@phosphor-icons/react"
import * as React from "react"

import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import { overlayBackdrop } from "@/shared/ui/overlay"

/**
 * Sheet: a 380px drawer docked to the right. By
 * default it does not block the page behind it (`modal={false}`, no backdrop), so people can keep
 * working in the table, and clicking elsewhere does not close it (X or Escape does). Pass
 * `modal` and `overlay` for a blocking drawer.
 */
function Sheet({ modal = false, disablePointerDismissal, ...props }: SheetPrimitive.Root.Props) {
  return (
    <SheetPrimitive.Root
      data-slot="sheet"
      modal={modal}
      // A docked drawer stays open while people click around the page; close it with X or Escape.
      disablePointerDismissal={disablePointerDismissal ?? !modal}
      {...props}
    />
  )
}

function SheetTrigger({ ...props }: SheetPrimitive.Trigger.Props) {
  return <SheetPrimitive.Trigger data-slot="sheet-trigger" {...props} />
}

function SheetClose({ ...props }: SheetPrimitive.Close.Props) {
  return <SheetPrimitive.Close data-slot="sheet-close" {...props} />
}

function SheetPortal({ ...props }: SheetPrimitive.Portal.Props) {
  return <SheetPrimitive.Portal data-slot="sheet-portal" {...props} />
}

function SheetOverlay({ className, ...props }: SheetPrimitive.Backdrop.Props) {
  return (
    <SheetPrimitive.Backdrop
      data-slot="sheet-overlay"
      className={cn(overlayBackdrop, className)}
      {...props}
    />
  )
}

function SheetContent({
  className,
  children,
  side = "right",
  overlay = false,
  showCloseButton = true,
  ...props
}: SheetPrimitive.Popup.Props & {
  side?: "right" | "left"
  overlay?: boolean
  showCloseButton?: boolean
}) {
  return (
    <SheetPortal>
      {overlay && <SheetOverlay />}
      <SheetPrimitive.Popup
        data-slot="sheet-content"
        data-side={side}
        className={cn(
          "fixed inset-y-0 z-50 flex h-full w-detail-panel max-w-full flex-col bg-surface text-sm leading-xs text-text transition-[transform,opacity] duration-200 ease-out outline-none data-ending-style:opacity-0 data-starting-style:opacity-0",
          "data-[side=right]:right-0 data-[side=right]:border-l data-[side=right]:border-border data-[side=right]:shadow-[-12px_0_32px_#10182814] data-[side=right]:data-ending-style:translate-x-10 data-[side=right]:data-starting-style:translate-x-10",
          "data-[side=left]:left-0 data-[side=left]:border-r data-[side=left]:border-border data-[side=left]:shadow-[12px_0_32px_#10182814] data-[side=left]:data-ending-style:-translate-x-10 data-[side=left]:data-starting-style:-translate-x-10",
          className,
        )}
        {...props}
      >
        {children}
        {showCloseButton && (
          <SheetPrimitive.Close
            data-slot="sheet-close"
            render={
              <Button
                variant="ghost"
                size="icon-xs"
                className="absolute top-3.5 right-3.5 size-7 text-text-secondary hover:text-text [&_svg:not([class*='size-'])]:size-3.5"
              />
            }
          >
            <XIcon weight="bold" />
            <span className="sr-only">Close</span>
          </SheetPrimitive.Close>
        )}
      </SheetPrimitive.Popup>
    </SheetPortal>
  )
}

function SheetHeader({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="sheet-header"
      className={cn("flex flex-col gap-1 border-b border-border p-4 pr-12", className)}
      {...props}
    />
  )
}

function SheetBody({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="sheet-body"
      className={cn("flex min-h-0 flex-1 flex-col gap-2.5 overflow-y-auto p-4", className)}
      {...props}
    />
  )
}

/** For two equal buttons, give each `size="sm" className="flex-1"`. */
function SheetFooter({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="sheet-footer"
      className={cn("mt-auto flex gap-2 border-t border-border px-4 py-3", className)}
      {...props}
    />
  )
}

function SheetTitle({ className, ...props }: SheetPrimitive.Title.Props) {
  return (
    <SheetPrimitive.Title
      data-slot="sheet-title"
      className={cn("text-base leading-[18px] font-semibold text-text", className)}
      {...props}
    />
  )
}

/** The mono line under the title, e.g. "CNV-88213 · WhatsApp". */
function SheetDescription({ className, ...props }: SheetPrimitive.Description.Props) {
  return (
    <SheetPrimitive.Description
      data-slot="sheet-description"
      className={cn("font-mono text-xs leading-xs text-text-tertiary", className)}
      {...props}
    />
  )
}

export {
  Sheet,
  SheetBody,
  SheetTrigger,
  SheetClose,
  SheetContent,
  SheetHeader,
  SheetFooter,
  SheetTitle,
  SheetDescription,
}
