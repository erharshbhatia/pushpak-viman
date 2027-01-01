// @vitest-environment jsdom
/**
 * The flow canvas's one-row bar (`features/flow-canvas/ui/bar`): Canvas | Outline, Show a path (a menu, then a
 * chip with ✕), Find a step, the Stages menu, the editing tools, Display and zoom. Every
 * control reaches the handler it is given. The canvas itself is covered by the flow specs.
 */
import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { createRef } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { CanvasBarProps } from "@/features/flow-canvas/model/canvas-bar"
import type { CanvasViews, ShownPath } from "@/features/flow-canvas/model/use-canvas-views"
import { CanvasBar } from "@/features/flow-canvas/ui/bar/CanvasBar"

afterEach(() => {
  cleanup()
})

function fakeViews(path: ShownPath | null = null): CanvasViews {
  return {
    mode: "canvas",
    setMode: vi.fn(),
    outline: { title: "", lines: [], numbers: new Map() },
    path,
    run: null,
    at: null,
    replay: vi.fn(),
    scenarios: [
      { index: 0, title: "Slow GPU; shared location" },
      { index: 1, title: "Stuck restart" },
    ],
    hasRun: false,
    show: vi.fn(),
    clear: vi.fn(),
    take: vi.fn(),
    back: vi.fn(),
    routeExits: [],
    stepName: (id) => id,
    open: vi.fn(),
    highlight: (base) => base,
    hasStages: true,
    openStages: true,
    setOpenStages: vi.fn(),
    coverage: false,
    setCoverage: vi.fn(),
  }
}

function props(over: Partial<CanvasBarProps> = {}): CanvasBarProps {
  return {
    views: fakeViews(),
    search: { ref: createRef(), query: "", onQuery: vi.fn(), onKeyDown: vi.fn(), count: null },
    editing: null,
    stages: {
      allCollapsed: false,
      allOpen: true,
      collapseAll: vi.fn(),
      expandAll: vi.fn(),
      resuggest: null,
    },
    problems: null,
    display: {
      showAll: false,
      setShowAll: vi.fn(),
      layout: "auto",
      setLayout: vi.fn(),
      layoutFixed: false,
      byStage: true,
      numbers: null,
    },
    zoom: { percent: 84, fit: vi.fn(), zoomIn: vi.fn(), zoomOut: vi.fn(), actualSize: vi.fn() },
    ...over,
  }
}

describe("Canvas bar", () => {
  it("switches the view and picks a path from the menu", async () => {
    const p = props()

    render(<CanvasBar {...p} />)
    await userEvent.click(screen.getByTestId("view-outline"))
    expect(p.views?.setMode).toHaveBeenCalledWith("outline")

    await userEvent.click(screen.getByTestId("show-path"))
    const menu = await screen.findByRole("menu")

    expect(
      within(menu).getByRole("menuitem", { name: "The last test chat (none yet)" }),
    ).toHaveProperty("ariaDisabled", "true")
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Stuck restart" }))
    expect(p.views?.show).toHaveBeenCalledWith({ kind: "scenario", index: 1 })
  })

  it("shows a picked path as a chip that clears", async () => {
    const views = fakeViews({
      source: { kind: "scenario", index: 0 },
      label: "Slow GPU; shared location",
      steps: [],
    })

    render(<CanvasBar {...props({ views })} />)
    const chip = screen.getByTestId("show-path")

    expect(chip.dataset.value).toBe("scenario:0")
    expect(chip.textContent).toContain("Path: Slow GPU; shared location")
    await userEvent.click(screen.getByTestId("clear-path"))
    expect(views.clear).toHaveBeenCalled()
  })

  it("collapses stages and sets the stage and display options from their menus", async () => {
    const p = props()

    render(<CanvasBar {...p} />)
    await userEvent.click(screen.getByTestId("flow-stages-menu"))
    expect((await screen.findByTestId("flow-expand-all")).getAttribute("aria-disabled")).toBe(
      "true",
    )
    await userEvent.click(screen.getByTestId("open-stages-on-path"))
    expect(p.views?.setOpenStages).toHaveBeenCalledWith(false, expect.anything())
    // A ticked option keeps the menu open; Collapse all closes it.
    await userEvent.click(await screen.findByTestId("flow-collapse-all"))
    expect(p.stages?.collapseAll).toHaveBeenCalled()

    await userEvent.click(screen.getByTestId("flow-display"))
    await userEvent.click(await screen.findByRole("menuitemcheckbox", { name: "Show all exits" }))
    expect(p.display.setShowAll).toHaveBeenCalledWith(true, expect.anything())
    await userEvent.click(screen.getByRole("menuitemradio", { name: "One line" }))
    expect(p.display.setLayout).toHaveBeenCalledWith("line")
  })

  it("zooms, fits and goes to actual size, each from its own button", async () => {
    const { zoom } = props()
    // How often each zoom handler has run so far.
    const calls = () => ({
      fit: vi.mocked(zoom.fit).mock.calls.length,
      zoomIn: vi.mocked(zoom.zoomIn).mock.calls.length,
      zoomOut: vi.mocked(zoom.zoomOut).mock.calls.length,
      actualSize: vi.mocked(zoom.actualSize).mock.calls.length,
    })

    render(<CanvasBar {...props({ zoom })} />)
    // The zoom button shows the current zoom; pressing it goes to actual size.
    expect(screen.getByTestId("flow-zoom").textContent).toBe("84%")

    await userEvent.click(screen.getByRole("button", { name: "Fit" }))
    expect(calls()).toEqual({ fit: 1, zoomIn: 0, zoomOut: 0, actualSize: 0 })
    await userEvent.click(screen.getByRole("button", { name: "Zoom in" }))
    expect(calls()).toEqual({ fit: 1, zoomIn: 1, zoomOut: 0, actualSize: 0 })
    await userEvent.click(screen.getByRole("button", { name: "Zoom out" }))
    expect(calls()).toEqual({ fit: 1, zoomIn: 1, zoomOut: 1, actualSize: 0 })
    await userEvent.click(screen.getByTestId("flow-zoom"))
    expect(calls()).toEqual({ fit: 1, zoomIn: 1, zoomOut: 1, actualSize: 1 })
  })

  it("offers undo, redo, tidy up and both duplicates while editing", async () => {
    const editing: NonNullable<CanvasBarProps["editing"]> = {
      canUndo: true,
      canRedo: false,
      undo: vi.fn(),
      redo: vi.fn(),
      canTidy: false,
      tidy: vi.fn(),
      duplicate: { step: vi.fn(), branch: vi.fn() },
    }

    render(<CanvasBar {...props({ editing, views: null })} />)
    expect(screen.queryByTestId("view-canvas")).toBeNull()
    await userEvent.click(screen.getByTestId("flow-undo"))
    expect(editing.undo).toHaveBeenCalled()
    expect(screen.getByTestId<HTMLButtonElement>("flow-redo").disabled).toBe(true)
    expect(screen.getByTestId<HTMLButtonElement>("flow-tidy").disabled).toBe(true)
    await userEvent.click(screen.getByTestId("flow-duplicate-menu"))
    await userEvent.click(await screen.findByTestId("flow-duplicate-branch"))
    expect(editing.duplicate?.branch).toHaveBeenCalled()
  })
})
