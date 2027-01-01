// @vitest-environment jsdom
/**
 * A look-up (FETCH) of a tool that marks whose data it reads (`identity_inputs`) looks as it did
 * before tools could say so: only the AI step has to fix those inputs.
 */
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import { nodePropertiesIn, outgoingOf } from "@/entities/flow/model/flow-edits"
import { NodeEditorPanel } from "@/pages/draft/ui/editors/NodeEditorPanel"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture } from "./fixtures"

const forms = formsOf(catalogFixture())
const catalog = editorCatalogFixture()
const TOOL = "instances.list_events"
const STEP = "look"

afterEach(() => {
  cleanup()
})

/** What the panel of a FETCH with `input` reads, with or without the tool's identity marks. */
function panelText(input: JsonObject, marked: boolean): string {
  const spec: JsonObject = {
    graph: { id: "demo", kind: "ROOT", connectors: ["gpucloud"] },
    entry: STEP,
    context: { events: { type: "list<gpucloud.InstanceEvent>", source: "ENTERPRISE" } },
    nodes: {
      [STEP]: {
        type: "FETCH",
        calls: { events: { tool: TOOL, input, save_as: "ctx.events" } },
        edges: { next: "done", error: "done" },
      },
      done: { type: "COMPLETE", outcome: "DONE" },
    },
  }
  const tools = catalog.tools.map((tool) =>
    Object.assign({}, tool, marked ? {} : { identity_inputs: [] }),
  )
  const { properties } = defined(
    nodePropertiesIn({ copy: { spec, layout: null }, nodeId: STEP, forms }),
    "properties of the look-up",
  )
  const { container, unmount } = render(
    <NodeEditorPanel
      graphId="demo"
      spec={spec}
      catalog={{ ...catalog, tools }}
      canvasId={STEP}
      type="FETCH"
      properties={properties}
      isNew={false}
      plan={forms.FETCH ?? []}
      labels={outgoingOf(spec, STEP)}
      targets={[]}
      diagnostics={[]}
      checkExpression={() => Promise.resolve({ valid: true, diagnostics: [] })}
      checkTemplate={() => Promise.resolve({ valid: true, diagnostics: [] })}
      onProperties={() => undefined}
      onEdges={() => undefined}
      onDelete={() => undefined}
      onClose={() => undefined}
    />,
  )
  const text = container.textContent ?? ""

  expect(screen.queryByText(/^Fixed for/)).toBeNull()
  unmount()

  return text
}

describe("a look-up of a tool with identity inputs", () => {
  const filled = { account_id: "ctx.account.account_id", instance_id: "ctx.target.instance_id" }

  it("uses a tool the catalog marks", () => {
    const tool = defined(
      catalog.tools.find((t) => t.name === TOOL),
      TOOL,
    )

    expect(asObject(JSON.parse(JSON.stringify(tool))).identity_inputs).toEqual(["account_id"])
  })

  it.each([
    ["complete", filled],
    ["empty", {}],
  ])("shows no other marker or warning when its inputs are %s", (_name, input) => {
    expect(panelText(input, true)).toBe(panelText(input, false))
  })
})
