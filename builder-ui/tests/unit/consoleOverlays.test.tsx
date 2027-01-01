// @vitest-environment jsdom
/**
 * Console overlays (src/shared/ui): menus, dialogs, the sheet and toasts. Behaviour only, not looks.
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { defined } from "@/shared/lib/defined"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/shared/ui/alert-dialog"
import { Button } from "@/shared/ui/button"
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/shared/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuNote,
  DropdownMenuTrigger,
} from "@/shared/ui/dropdown-menu"
import { Input } from "@/shared/ui/input"
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/shared/ui/sheet"

// The full suite runs many files at once; give these UI tests room.

afterEach(() => {
  cleanup()
})

describe("DropdownMenu", () => {
  it("runs enabled items and ignores disabled ones", async () => {
    const onEdit = vi.fn()
    const onDeactivate = vi.fn()

    render(
      <DropdownMenu>
        <DropdownMenuTrigger render={<Button aria-label="Actions for Robin" />} />
        <DropdownMenuContent>
          <DropdownMenuItem onClick={onEdit}>Edit name</DropdownMenuItem>
          <DropdownMenuItem disabled onClick={onDeactivate}>
            Deactivate
          </DropdownMenuItem>
          <DropdownMenuNote>
            You&apos;re the only active Admin. Make someone else an Admin first.
          </DropdownMenuNote>
        </DropdownMenuContent>
      </DropdownMenu>,
    )

    await userEvent.click(screen.getByRole("button", { name: "Actions for Robin" }))
    expect(await screen.findByText(/only active Admin/)).toBeTruthy()
    const deactivate = screen.getByRole("menuitem", { name: "Deactivate" })

    expect(deactivate.getAttribute("aria-disabled")).toBe("true")
    await userEvent.click(deactivate)
    expect(onDeactivate).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole("menuitem", { name: "Edit name" }))
    expect(onEdit).toHaveBeenCalledOnce()
  })
})

function AddUser() {
  return (
    <Dialog>
      <DialogTrigger render={<Button />}>Add user</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add user</DialogTitle>
        </DialogHeader>
        <DialogBody>
          <Input aria-label="Work email" />
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

describe("Dialog", () => {
  it("opens with its title, and Cancel, the close button or Escape close it", async () => {
    const user = userEvent.setup()

    render(<AddUser />)

    await user.click(screen.getByRole("button", { name: "Add user" }))
    expect(await screen.findByRole("dialog", { name: "Add user" })).toBeTruthy()
    await user.click(screen.getByRole("button", { name: "Cancel" }))
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())

    await user.click(screen.getByRole("button", { name: "Add user" }))
    await screen.findByRole("dialog")
    await user.click(screen.getByRole("button", { name: "Close" }))
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())

    await user.click(screen.getByRole("button", { name: "Add user" }))
    await screen.findByRole("dialog")
    await user.keyboard("{Escape}")
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
  })
})

describe("AlertDialog", () => {
  it("asks one question; Cancel does nothing, the action runs", async () => {
    const onDeactivate = vi.fn()
    const user = userEvent.setup()

    render(
      <AlertDialog>
        <AlertDialogTrigger render={<Button variant="destructive" />}>
          Deactivate
        </AlertDialogTrigger>
        <AlertDialogContent>
          <AlertDialogTitle>Deactivate Robin Vale?</AlertDialogTitle>
          <AlertDialogCancel />
          <AlertDialogAction variant="destructive" onClick={onDeactivate}>
            Deactivate
          </AlertDialogAction>
        </AlertDialogContent>
      </AlertDialog>,
    )

    await user.click(screen.getByRole("button", { name: "Deactivate" }))
    expect(await screen.findByRole("alertdialog", { name: "Deactivate Robin Vale?" })).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Close" })).toBeNull()
    await user.click(screen.getByRole("button", { name: "Cancel" }))
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    expect(onDeactivate).not.toHaveBeenCalled()

    await user.click(screen.getByRole("button", { name: "Deactivate" }))
    const dialog = await screen.findByRole("alertdialog")

    await user.click(
      defined(dialog.querySelector("[data-slot=alert-dialog-action]"), "deactivate confirm button"),
    )
    expect(onDeactivate).toHaveBeenCalledOnce()
  })
})

describe("Sheet", () => {
  it("stays open while the page behind is used, and closes with its close button", async () => {
    const onPageClick = vi.fn()
    const user = userEvent.setup()

    render(
      <>
        <Button onClick={onPageClick}>Next chat</Button>
        <Sheet>
          <SheetTrigger render={<Button />}>Open conversation</SheetTrigger>
          <SheetContent>
            <SheetHeader>
              <SheetTitle>Conversation</SheetTitle>
            </SheetHeader>
          </SheetContent>
        </Sheet>
      </>,
    )

    await user.click(screen.getByRole("button", { name: "Open conversation" }))
    expect(await screen.findByRole("dialog", { name: "Conversation" })).toBeTruthy()

    await user.click(screen.getByRole("button", { name: "Next chat" }))
    expect(onPageClick).toHaveBeenCalledOnce()
    expect(screen.getByRole("dialog", { name: "Conversation" })).toBeTruthy()

    await user.click(screen.getByRole("button", { name: "Close" }))
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
  })
})
