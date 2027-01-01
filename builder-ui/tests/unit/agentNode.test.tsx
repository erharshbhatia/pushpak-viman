// @vitest-environment jsdom
/**
 * The AGENT step across the builder: its editor asks for the values it starts from (`input`) and
 * its time limit once, an input name the engine refuses is flagged, a time limit ends the step
 * through `error` (never a `timeout` way out), and the card and the drawer say what it does.
 */
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { useState } from "react"
import { afterEach, describe, expect, it } from "vitest"

import { withBind } from "@/entities/flow/model/agent-tools"
import { formsOf } from "@/entities/flow/model/catalog"
import { configuredExits } from "@/entities/flow/model/catalog-exits"
import { toolsUsed } from "@/entities/flow/model/connectors"
import { nodeConfigOf } from "@/entities/flow/model/document"
import { canFire, canTimeOut } from "@/entities/flow/model/exit-plan"
import { nodePropertiesIn, outgoingOf } from "@/entities/flow/model/flow-edits"
import { plainDiagnostic } from "@/entities/flow/model/plain-errors"
import { nodeSpec } from "@/entities/flow/model/spec"
import { storyDoc, storyOf } from "@/entities/flow/model/story"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { describe as describeStep } from "@/features/flow-canvas/model/describe"
import { exitChoices, typeGroups } from "@/features/flow-canvas/model/exit-choices"
import { toolOperations } from "@/pages/draft/model/tests/positions"
import { NodeEditorPanel } from "@/pages/draft/ui/editors/NodeEditorPanel"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, graphFixture } from "./fixtures"

const catalog = catalogFixture()
const editorCatalog = editorCatalogFixture()
const forms = formsOf(catalog)
const plan = forms.AGENT ?? []
const HEALTH = "instances.get_health"
const EVENTS = "instances.list_events"
const vocabulary = vocabularyFrom({ ...editorCatalog, subgraphs: catalog.subgraphs })
const { spec, layout } = graphFixture("diagnose_gpu_issue")
const STEP = "investigate"
const stored = asObject(asObject(spec.nodes)[STEP])

afterEach(() => {
  cleanup()
})

/** The panel of the stored AGENT step (or of `config` in its place); returns its live settings. */
function openPanel(changes: JsonObject = {}): { config: () => JsonObject } {
  const changed: JsonObject = {
    ...spec,
    nodes: { ...asObject(spec.nodes), [STEP]: { ...stored, ...changes } },
  }
  const read = defined(
    nodePropertiesIn({ copy: { spec: changed, layout }, nodeId: STEP, forms }),
    `properties of ${STEP}`,
  )
  let current = read.properties

  function Panel() {
    const [properties, setProperties] = useState(read.properties)

    current = properties

    return (
      <NodeEditorPanel
        graphId="diagnose_gpu_issue"
        spec={changed}
        catalog={editorCatalog}
        canvasId={STEP}
        type="AGENT"
        properties={properties}
        isNew={false}
        plan={plan}
        labels={outgoingOf(changed, STEP)}
        targets={[]}
        diagnostics={[]}
        checkExpression={() => Promise.resolve({ valid: true, diagnostics: [] })}
        checkTemplate={() => Promise.resolve({ valid: true, diagnostics: [] })}
        onProperties={setProperties}
        onEdges={() => undefined}
        onDelete={() => undefined}
        onClose={() => undefined}
      />
    )
  }

  render(<Panel />)

  return { config: () => nodeConfigOf(current, plan).config }
}

describe("the AGENT editor", () => {
  it("shows every value the step starts from and its time limit, once", () => {
    openPanel()
    const input = screen.getByTestId("field-input")

    Object.keys(asObject(stored.input)).forEach((name, i) => {
      const key = within(input).getByTestId<HTMLInputElement>(`field-input-key-${i}`)

      expect(key.value).toBe(name)
      expect(within(input).queryByTestId(`field-input-name-${i}`)).toBeNull()
    })
    expect(screen.getAllByText("Stop after…")).toHaveLength(1)
    // The common time limit every waiting step gets is not repeated.
    expect(screen.queryByText("Stop waiting after…")).toBeNull()
  })

  it("adds a value under a name the engine accepts, and saves it", () => {
    const { config } = openPanel()
    const count = Object.keys(asObject(stored.input)).length

    fireEvent.click(
      within(screen.getByTestId("field-input")).getByRole("button", { name: "+ input" }),
    )
    expect(screen.queryByTestId(`field-input-name-${count}`)).toBeNull()
    expect(Object.keys(asObject(config().input))).toEqual([
      ...Object.keys(asObject(stored.input)),
      "input",
    ])
  })

  it("flags a name the engine refuses", () => {
    openPanel({ input: { account_id: "ctx.account.account_id", "Instance ID": "ctx.target" } })
    expect(screen.queryByTestId("field-input-name-0")).toBeNull()
    expect(screen.getByTestId("field-input-name-1").textContent).toContain("lowercase letters")
  })

  it("reads a time limit back as it is stored", () => {
    const { config } = openPanel()

    expect(config().timeout).toBe("45s")
    expect(config().input).toEqual(stored.input)
  })
})

describe("the arguments fixed for a tool", () => {
  const BOUND = { tool: HEALTH, bind: { account_id: "ctx.account.account_id" } }

  it("reads both forms and saves them back as they are", () => {
    const tools = [EVENTS, BOUND, { tool: "knowledge.search", bind: {} }]
    const { config } = openPanel({ tools })

    expect(config().tools).toEqual(tools)
    expect(screen.getByTestId("field-tools[1].bind-chip-account_id")).toBeTruthy()
  })

  it("asks for the identity inputs and offers the others", () => {
    openPanel({ tools: [HEALTH] })
    const bound = screen.getByTestId("field-tools-bind-0")

    expect(
      within(bound).getByTestId("field-tools[0].bind-row-account_id").textContent,
    ).not.toContain("(optional)")
    expect(within(bound).getByTestId("field-tools[0].bind-missing").textContent).toContain(
      "Still needed",
    )
    expect(within(bound).getByTestId("field-tools[0].bind-add-instance_id")).toBeTruthy()
  })

  it("fixes one more argument and lets it go again, leaving the other tools alone", () => {
    const { config } = openPanel({ tools: [EVENTS, BOUND] })

    fireEvent.click(screen.getByTestId("field-tools[1].bind-add-instance_id"))
    expect(config().tools).toEqual([
      EVENTS,
      { tool: HEALTH, bind: { account_id: "ctx.account.account_id", instance_id: "" } },
    ])
    const row = screen.getByTestId("field-tools[1].bind-row-instance_id")

    fireEvent.click(within(row).getByRole("button", { name: /^Remove/ }))
    expect(config().tools).toEqual([EVENTS, BOUND])
  })

  it("keeps the bindings of the tools that stay when one is unticked", () => {
    const { config } = openPanel({ tools: [EVENTS, BOUND] })
    const events = defined(
      within(screen.getByTestId("field-tools"))
        .getAllByRole("checkbox")
        .find((box) => box.closest("label")?.title === EVENTS),
      `the checkbox of ${EVENTS}`,
    )

    fireEvent.click(events)
    expect(config().tools).toEqual([BOUND])
  })

  it("goes from a name to a mapping and back, and keeps keys it does not know", () => {
    const bind = { instance_id: "ctx.target.instance_id" }

    expect(withBind({ value: [HEALTH], index: 0, bind })).toEqual([{ tool: HEALTH, bind }])
    expect(withBind({ value: [{ tool: HEALTH, bind }], index: 0, bind: {} })).toEqual([HEALTH])
    expect(withBind({ value: [{ tool: HEALTH, bind, note: "x" }], index: 0, bind: {} })).toEqual([
      { tool: HEALTH, note: "x" },
    ])
  })

  it("counts a bound tool everywhere a tool is counted", () => {
    const node = { ...stored, tools: [{ tool: HEALTH, bind: { tool: "ctx.kind" } }] }

    expect(toolsUsed({ nodes: { [STEP]: node } })).toEqual([HEALTH])
    expect(
      toolOperations([{ path: STEP, graphId: "diagnose_gpu_issue", nodeId: STEP, node }]),
    ).toEqual([HEALTH])
  })
})

describe("the ways out of an AGENT step", () => {
  it("a time limit adds no `timeout` way out: running out of time follows `error`", () => {
    expect(canTimeOut("AGENT")).toBe(false)
    expect(canFire("timeout", { type: "AGENT", guarded: false, switched: false })).toBe(false)
    expect(canFire("error", { type: "AGENT", guarded: false, switched: false })).toBe(true)
    expect(configuredExits({ label: STEP, type: "AGENT", timeout: "45s" })).toEqual([])
    // Another step with a time limit keeps its way out.
    expect(configuredExits({ label: STEP, type: "EXTRACT", timeout: "45s" })).toEqual(["timeout"])
    const offered = exitChoices({ spec, stepId: STEP, catalog }).map((c) => c.label)

    expect(offered).toEqual(expect.arrayContaining(["next", "error"]))
    expect(offered).not.toContain("timeout")
  })
})

describe("what the canvas says about an AGENT step", () => {
  const node = nodeSpec(STEP, stored)

  it("the card names it and lists what it may look up, in the catalog’s words", () => {
    const story = storyOf({
      node: { id: "agent_1a2b3c4d", type: "AGENT", config: stored },
      doc: storyDoc(spec, vocabulary),
      vocabulary,
    })

    expect(story.title).toBe("Investigate with AI")
    expect(story.lines.map((l) => l.text)).toContain(
      "May look up: Check an instance's GPU health, List recent events of an instance, Search the help articles",
    )
  })

  it("the drawer says what it starts from and when it gives up", () => {
    const { sentence, settings } = describeStep({ node, spec, vocabulary })

    expect(sentence).toBe("Lets the AI look things up by itself and saves what it found.")
    expect(settings.map((s) => s.label)).toEqual(
      expect.arrayContaining(["May look up", "Starts from", "Gives up after"]),
    )
  })

  it("is an ordinary step to add: nothing calls it a preview or unavailable", () => {
    const choice = defined(
      typeGroups(catalog)
        .flatMap(([, items]) => items)
        .find((i) => i.type === "AGENT"),
      "AGENT in the list of steps to add",
    )

    expect(`${choice.title} ${choice.purpose} ${choice.tip}`).not.toMatch(
      /preview|not (yet )?(available|runnable)|unavailable|coming/i,
    )
  })
})

/** The plain sentence of a finding, with one tool title known. */
const sentence = (code: string, message: string, path = "nodes.find_cause.tools") =>
  plainDiagnostic({
    d: { code, message, yaml_path: path },
    words: { toolTitle: (tool) => (tool === "instances.get_health" ? "Read health" : null) },
  }).sentence

describe("what a finding about a fixed argument says", () => {
  it("names the tool and every identity input left to the model (V044)", () => {
    const said = sentence(
      "V044",
      "the model could choose whose data 'instances.get_health' reads: account_id, instance_id not bound",
    )

    expect(said).toContain("AI could choose whose data ‘Read health’ reads")
    expect(said).toContain("‘Account id’ and ‘Instance id’")
  })

  it("names the argument the tool does not have, or whose value is wrong (V045)", () => {
    expect(sentence("V045", "tool 'instances.get_health' has no input 'region'")).toBe(
      "‘Read health’ has no input called ‘Region’: remove that fixed value.",
    )
    expect(
      sentence(
        "V045",
        "input 'account_id' of instances.get_health is a string, but ctx.count is an integer",
      ),
    ).toBe(
      "The value fixed for ‘Account id’ of ‘Read health’ is the wrong kind: pick another value.",
    )
  })
})
