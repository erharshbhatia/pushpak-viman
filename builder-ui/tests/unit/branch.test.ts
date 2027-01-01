/**
 * The BRANCH editor: routing by conditions (if / else if / otherwise over the guarded
 * `next` list) or by the value of a field (`switch` cases), switching modes, the one case-value
 * rule for add and rename, enum mismatches, and the other exits. Rendered over the stored
 * BRANCH nodes of restart_instance, each opens in the builder.
 */
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import { documentToCanvas } from "@/entities/flow/model/document"
import { readOutgoing, type OutgoingLabel } from "@/entities/flow/model/outgoing"
import {
  branchModeOf,
  caseLabels,
  caseMismatch,
  caseValueProblem,
  modeSwitchLoss,
  readConditionRoutes,
  routeLabel,
  routeRemaining,
  strayLabels,
  toConditionsMode,
  toValueMode,
  writeConditionRoutes,
} from "@/pages/draft/model/editors/edges/branch-model"
import { NodeEditorPanel } from "@/pages/draft/ui/editors/NodeEditorPanel"
import { defined } from "@/shared/lib/defined"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, graphFixture } from "./fixtures"
import { objectMapAt } from "./support/json"

const catalog = editorCatalogFixture()
const forms = formsOf(catalogFixture())

const list = (targets: { to: string; when?: string | null }[]): OutgoingLabel => ({
  label: "next",
  form: "list",
  targets: targets.map((t) => ("when" in t ? { to: t.to, when: t.when } : { to: t.to })),
})

describe("conditions mode", () => {
  it("reads a guarded next as if / else if / otherwise, and a plain next as otherwise", () => {
    const labels = [
      list([
        { to: "a", when: "ctx.x == 1" },
        { to: "b", when: "ctx.x == 2" },
        { to: "c", when: null },
      ]),
    ]

    expect(readConditionRoutes(labels)).toMatchObject({
      routes: [
        { when: "ctx.x == 1", to: "a" },
        { when: "ctx.x == 2", to: "b" },
      ],
      otherwise: "c",
      irregular: null,
    })
    expect(
      readConditionRoutes([{ label: "next", form: "single", targets: [{ to: "z" }] }]),
    ).toEqual({
      routes: [],
      otherwise: "z",
      irregular: null,
    })
    expect(readConditionRoutes([])).toEqual({ routes: [], otherwise: "", irregular: null })
    expect(
      readConditionRoutes([list([{ to: "c" }, { to: "a", when: "ctx.x" }])]).irregular,
    ).not.toBeNull()
  })

  it("writes rows with a target as the guarded list; rows without one wait", () => {
    const error: OutgoingLabel = { label: "error", form: "single", targets: [{ to: "oops" }] }
    const out = writeConditionRoutes({
      labels: [error],
      routes: [
        { when: "ctx.region == 'EU'", to: "eu" },
        { when: "ctx.tries > 2", to: "" },
      ],
      otherwise: "other",
    })

    expect(out).toEqual([
      {
        label: "next",
        form: "list",
        targets: [{ to: "eu", when: "ctx.region == 'EU'" }, { to: "other" }],
      },
      error,
    ])
    // The last condition removed: the stored else entry keeps its list form.
    const stored = list([
      { to: "a", when: "ctx.x" },
      { to: "c", when: null },
    ])

    expect(writeConditionRoutes({ labels: [stored], routes: [], otherwise: "c" })).toEqual([
      list([{ to: "c", when: null }]),
    ])
    // Only an otherwise: a plain edge.
    expect(
      writeConditionRoutes({ labels: [], routes: [{ when: "", to: "" }], otherwise: "other" }),
    ).toEqual([{ label: "next", form: "single", targets: [{ to: "other" }] }])
    // Nothing routed: no next at all.
    expect(
      writeConditionRoutes({ labels: [error], routes: [{ when: "x.y", to: "" }], otherwise: "" }),
    ).toEqual([error])
  })

  it("keeps a stored condition and the entry keys it does not edit", () => {
    const stored = list([
      { to: "a", when: "ctx.x == 1" },
      { to: "c", when: null },
    ])

    defined(stored.targets[0], "first stored target").extra = { note: "kept" }
    const { routes, otherwise } = readConditionRoutes([stored])
    const out = writeConditionRoutes({ labels: [stored], routes, otherwise })

    expect(out).toEqual([stored])
  })
})

describe("value mode", () => {
  const cases: OutgoingLabel[] = [
    { label: "DONE", form: "single", targets: [{ to: "done" }] },
    { label: "default", form: "single", targets: [{ to: "other" }] },
    { label: "unknown", form: "single", targets: [{ to: "missing" }] },
  ]

  it("cases are the labels besides default, next and the other exits", () => {
    expect(caseLabels(cases).map((g) => g.label)).toEqual(["DONE"])
    expect(
      routeLabel({ labels: cases, label: "FAILED", to: "failed" }).map((g) => g.label),
    ).toEqual(["DONE", "default", "unknown", "FAILED"])
    expect(routeLabel({ labels: cases, label: "DONE", to: "" }).map((g) => g.label)).toEqual([
      "default",
      "unknown",
    ])
    expect(
      routeRemaining({ labels: cases, values: ["DONE", "FAILED", "EXPIRED"], to: "x" }).map(
        (g) => g.label,
      ),
    ).toEqual(["DONE", "default", "unknown", "FAILED", "EXPIRED"])
  })

  it("one rule for adding and renaming a case, with a reason", () => {
    expect(caseValueProblem({ text: "GOLD", kind: "text", taken: ["DONE"] })).toBeNull()
    expect(caseValueProblem({ text: "NOT DONE", kind: "text", taken: [] })).toMatch(
      /letters, digits and _/,
    )
    expect(caseValueProblem({ text: "done-late", kind: "text", taken: [] })).toMatch(
      /letters, digits and _/,
    )
    expect(caseValueProblem({ text: "'DONE'", kind: "text", taken: [] })).toMatch(
      /letters, digits and _/,
    )
    expect(caseValueProblem({ text: "DONE", kind: "text", taken: ["DONE"] })).toMatch(
      /already has a route/,
    )
    expect(caseValueProblem({ text: "default", kind: "text", taken: [] })).toMatch(/another exit/)
    expect(caseValueProblem({ text: "unknown", kind: "text", taken: [] })).toMatch(/another exit/)
    expect(caseValueProblem({ text: "", kind: "text", taken: [] })).toBe("enter a value")
    expect(caseValueProblem({ text: "3", kind: "whole number", taken: [] })).toBeNull()
    expect(caseValueProblem({ text: "3.5", kind: "whole number", taken: [] })).toMatch(
      /whole number/,
    )
    expect(
      caseValueProblem({ text: "DOEN", kind: "text", taken: [], fixed: ["DONE", "FAILED"] }),
    ).toMatch(/not one of DONE, FAILED/)
  })

  it("flags a case that can never match the enum", () => {
    expect(
      caseMismatch({ value: "DOEN", fixed: ["DONE", "FAILED"], field: "the restart status" }),
    ).toBe("can never match: the restart status is one of DONE, FAILED")
    expect(caseMismatch({ value: "DONE", fixed: ["DONE"], field: "x" })).toBeNull()
    expect(caseMismatch({ value: "ANY", fixed: null, field: "x" })).toBeNull()
  })
})

describe("switching modes", () => {
  it("says what would be removed, or nothing when nothing would be", () => {
    const conditions = [
      list([
        { to: "a", when: "x.a" },
        { to: "b", when: "x.b" },
        { to: "c", when: "x.c" },
        { to: "d" },
      ]),
    ]

    expect(modeSwitchLoss({ mode: "conditions", labels: conditions })).toBe(
      "3 conditions and the otherwise route will be removed",
    )
    expect(modeSwitchLoss({ mode: "conditions", labels: [] })).toBeNull()
    const cases: OutgoingLabel[] = [
      { label: "DONE", form: "single", targets: [{ to: "p" }] },
      { label: "FAILED", form: "single", targets: [{ to: "f" }] },
      { label: "default", form: "single", targets: [{ to: "o" }] },
      { label: "error", form: "single", targets: [{ to: "e" }] },
    ]

    expect(modeSwitchLoss({ mode: "value", labels: cases })).toBe(
      "2 cases and the “anything else” route will be removed",
    )
    expect(modeSwitchLoss({ mode: "value", labels: [defined(cases[3], "fourth case")] })).toBeNull()
    // A switch with no cases yet is still something to lose.
    expect(modeSwitchLoss({ mode: "value", labels: [], switchText: "ctx.a + ctx.b" })).toBe(
      "the field (ctx.a + ctx.b) will be removed",
    )
  })

  it("removes only the other mode’s routes and keeps the other exits", () => {
    const labels: OutgoingLabel[] = [
      list([{ to: "a", when: "x.a" }, { to: "d" }]),
      { label: "unknown", form: "single", targets: [{ to: "u" }] },
    ]

    expect(toValueMode(labels).map((g) => g.label)).toEqual(["unknown"])
    const value: OutgoingLabel[] = [
      { label: "DONE", form: "single", targets: [{ to: "p" }] },
      { label: "default", form: "single", targets: [{ to: "o" }] },
      { label: "skip", form: "single", targets: [{ to: "s" }] },
    ]
    const back = toConditionsMode({ switch: "ctx.s", guard: "has(ctx.s)" }, value)

    expect(back.labels.map((g) => g.label)).toEqual(["skip"])
    expect(back.config).toEqual({ guard: "has(ctx.s)" })
    // A switch stored as null goes back to null (normalised graphs carry null for unset fields).
    expect(toConditionsMode({ switch: "ctx.s" }, []).config).toEqual({})
    expect(branchModeOf({ switch: "ctx.s" })).toBe("value")
    expect(branchModeOf({ switch: null })).toBe("conditions")
  })

  it("lists labels the mode does not use instead of dropping them", () => {
    const labels: OutgoingLabel[] = [
      { label: "DONE", form: "single", targets: [{ to: "p" }] },
      { label: "next", form: "single", targets: [{ to: "n" }] },
      { label: "error", form: "single", targets: [{ to: "e" }] },
    ]

    expect(strayLabels("conditions", labels)).toEqual(["DONE"])
    expect(strayLabels("value", labels)).toEqual(["next"])
  })
})

describe("the BRANCH editor over restart_instance", () => {
  const graph = graphFixture("restart_instance")
  const canvas = documentToCanvas({ spec: graph.spec, layout: graph.layout, forms })
  const render = (nodeId: string) => {
    const node = defined(
      canvas.nodes.find((n) => n.id === nodeId),
      `canvas node ${nodeId}`,
    )

    return renderToStaticMarkup(
      createElement(NodeEditorPanel, {
        graphId: graph.graph_id,
        spec: graph.spec,
        catalog,
        canvasId: nodeId,
        type: "BRANCH",
        properties: node.data.properties,
        isNew: false,
        plan: forms.BRANCH ?? [],
        labels: readOutgoing(nodeId, canvas.edges),
        targets: canvas.nodes.map((n) => ({ id: n.id, label: n.id, type: n.data.type })),
        diagnostics: [],
        checkExpression: () => Promise.resolve({ valid: true, diagnostics: [] }),
        checkTemplate: () => Promise.resolve({ valid: true, diagnostics: [] }),
        onProperties: () => undefined,
        onEdges: () => undefined,
        onDelete: () => undefined,
        onClose: () => undefined,
      }),
    )
  }
  const branches = Object.entries(objectMapAt(graph.spec.nodes, "spec.nodes")).filter(
    ([, n]) => n.type === "BRANCH",
  )

  it.each(branches.map(([id]) => id))(
    "%s opens in the builder, never as a custom expression",
    (id) => {
      const html = render(id)

      expect(html).toContain('data-testid="branch-routing"')
      expect(html).not.toContain("custom rule")
      expect(html).not.toContain('data-testid="edges-editor"')
      expect(html).toContain('data-testid="branch-other-exits"')
      // The other ways out are the plain rows every panel uses.
      expect(html).not.toContain("Other exits")
      expect(html).not.toContain("+ exit<")
      expect(html).not.toMatch(/>(error|timeout|unknown)</)
      expect(html).toContain("+ another way out…")
    },
  )

  it("a switch on an enum lists every value with a target, plus anything else", () => {
    const html = render("route_progress")

    expect(html).toContain('data-testid="branch-value"')

    for (const value of ["IN_PROGRESS", "SUCCEEDED", "FAILED"])
      expect(html).toContain(`data-testid="branch-case-${value}"`)

    expect(html).toContain('data-testid="branch-case-default"')
    expect(html).toContain("ctx.progress.status")
    // The radio shows the mode; `next` and the exits are never cases.
    expect(html.match(/<[^>]*data-testid="branch-mode-value"[^>]*>/)?.[0]).toContain(
      'aria-checked="true"',
    )
    expect(html).not.toContain('data-testid="branch-case-next"')
  })

  it("a guarded next shows if / else if / otherwise rows with a plain-English preview", () => {
    const html = render("how_many")

    expect(html).toContain('data-testid="branch-conditions"')
    expect(html).toContain('data-testid="branch-route-0"')
    expect(html).toContain('data-testid="branch-route-1"')
    expect(html).toContain(">If ")
    expect(html).toContain("Else if")
    expect(html).toContain("if Instances is empty")
    expect(html).toContain("if Instances has exactly 1 item")
    expect(html).toContain("Otherwise go to")
    expect(html).not.toContain("edge label")
    expect(html).not.toContain("+ condition")
  })
})
