// @vitest-environment jsdom
/**
 * The canvas palette (features/flow-canvas/ui/Palette): the kinds of step by
 * group, each with its kind's colour, added by click; steps still in preview only when asked
 * for. Dragging onto the canvas is covered by tests/e2e/branch.spec.ts and flow-edit specs.
 */
import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { BuilderCatalog, NodeTypeInfo, SubgraphInfo } from "@/entities/flow/model/catalog"
import { nodeForm, type NodeForm } from "@/entities/flow/model/schema-form"
import { Palette } from "@/features/flow-canvas/ui/Palette"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"

import catalogFile from "../fixtures/catalog.json"

/** The engine's catalog fixture with its forms (jsdom has no file URLs for the fixtures helper). */
function catalogFixture(): BuilderCatalog {
  const file: {
    nodeTypes: NodeTypeInfo[]
    subgraphs: SubgraphInfo[]
    schemas: Record<string, PydanticSchema>
  } = catalogFile
  const forms: Record<string, NodeForm> = {}

  for (const [type, schema] of Object.entries(file.schemas)) forms[type] = nodeForm(schema)

  return { nodeTypes: file.nodeTypes, forms, subgraphs: file.subgraphs }
}

beforeEach(() => {
  window.localStorage.removeItem("builder.showPreviewTypes")
})

afterEach(() => {
  cleanup()
})

describe("Canvas palette", () => {
  it("lists the steps by group with their kind's colour, and a click adds one", async () => {
    const onAdd = vi.fn()

    render(<Palette catalog={catalogFixture()} onAdd={onAdd} />)

    const palette = screen.getByTestId("flow-palette")
    const ask = within(palette).getByTestId("palette-COLLECT")

    expect(within(palette).getByText("Talk to the customer")).toBeTruthy()
    expect(ask.textContent).toBe("Ask for information")
    expect(ask.querySelector(".g-talk")).not.toBeNull()
    expect(ask.getAttribute("draggable")).toBe("true")
    await userEvent.click(ask)
    expect(onAdd).toHaveBeenLastCalledWith("COLLECT")
  })

  it("offers the AI investigation like any other step: it runs", () => {
    render(<Palette catalog={catalogFixture()} onAdd={vi.fn()} />)

    expect(screen.getByTestId("palette-AGENT").textContent).toBe("Investigate with AI")
  })

  it("shows steps still in preview only when the switch is on, and remembers it", async () => {
    // The engine runs every type today; an engine that cannot run one yet marks it so.
    const stored = catalogFixture()
    const catalog = {
      ...stored,
      nodeTypes: stored.nodeTypes.map((t) =>
        t.type === "FAIL" ? Object.assign({}, t, { runnable: false }) : t,
      ),
    }

    render(<Palette catalog={catalog} onAdd={vi.fn()} />)

    expect(screen.queryByTestId("palette-FAIL")).toBeNull()
    await userEvent.click(screen.getByRole("switch", { name: "Show steps still in preview" }))
    expect(screen.getByTestId("palette-FAIL")).toBeTruthy()
    expect(window.localStorage.getItem("builder.showPreviewTypes")).toBe("1")
  })
})
