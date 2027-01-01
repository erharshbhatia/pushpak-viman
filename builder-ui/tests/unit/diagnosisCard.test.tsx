// @vitest-environment jsdom
/**
 * The diagnosis card (features/check-run/ui/DiagnosisCard) and the test run report around it
 * (features/check-run/ui/CheckReport CheckRunView), rendered for real: plain words, the planned and taken
 * route, the evidence table, each fix's action reaching its host, copying, and the report's
 * filters.
 */
import { cleanup, screen } from "@testing-library/react"
import userEvent, { type UserEvent } from "@testing-library/user-event"
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { CheckRunView } from "@/features/check-run/ui/CheckReport"
import { DiagnosisCard, type DiagnosisHost } from "@/features/check-run/ui/DiagnosisCard"
import type { Diagnosis, FixAction } from "@/shared/api/builder/diagnosis"
import { defined } from "@/shared/lib/defined"

import { checkReport, checkRun, reportDiagnosis, scenarioReport } from "./support/dto-factories"
import { renderWithApi } from "./support/render"

beforeAll(() => {
  // jsdom has no scrolling; a saved fix's confirmation scrolls itself into view.
  Element.prototype.scrollIntoView = () => undefined
})

afterEach(() => {
  cleanup()
})

/** A node's text, its parts joined by spaces as a reader would see them. */
function words(node: Node): string {
  return [...node.childNodes]
    .map(textOf)
    .join(" ")
    .replace(/\s+/g, " ")
    .replace(/\(\s+/g, "(")
    .replace(/\s+\)/g, ")")
    .trim()
}

/** A text node's text, or an element's words. */
function textOf(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent ?? ""

  return words(node)
}

const diagnosis = (action: FixAction = "EDIT_TEST"): Diagnosis => ({
  outcome: "FAILED",
  category: "EXPECTATION_MISMATCH",
  blame: "TEST",
  headline: "The ending did not match",
  why: "The customer cancelled.",
  step: {
    index: 2,
    entry_kind: "user",
    node: "confirm",
    node_label: "Confirm restart",
    expected_edge: null,
    taken_edge: null,
    location: null,
  },
  route: { planned: ["confirm->restarted:yes"], taken: ["confirm->end:no"], diverged_at: 0 },
  evidence: {
    checks: [{ check: "outcome", expected: "RESTARTED", actual: "CANCELLED" }],
    transcript_tail: ["Customer pressed No"],
    tool: null,
    tool_error: null,
    detail: "Raw engine detail",
  },
  fixes: [
    {
      action,
      title: "A useful fix",
      detail: "Review the expected ending.",
      target: { entry_index: 2, check: "outcome", suggested_value: "CANCELLED" },
    },
  ],
})
let host: DiagnosisHost
let user: UserEvent

/** Renders a card, and gives back a way to draw it again with other props in its place. */
function show(props: Parameters<typeof DiagnosisCard>[0]) {
  const { rerender } = renderWithApi(<DiagnosisCard {...props} />)

  return (next: Parameters<typeof DiagnosisCard>[0]) => rerender(<DiagnosisCard {...next} />)
}

const render = (action: FixAction = "EDIT_TEST", rerun = false) =>
  show({ diagnosis: diagnosis(action), host, rerun })
/** The card's words. */
const cardWords = () => words(screen.getByRole("region", { name: "Why this did not pass" }))
/** The route edges drawn, by their state. */
const routeStates = () =>
  [
    ...screen
      .getByLabelText("Planned and taken route")
      .querySelectorAll<HTMLElement>("li[data-state]"),
  ].map((li) => li.dataset.state)
/** Where the page's links go. */
const linkTargets = () => [...document.querySelectorAll("a")].map((a) => a.getAttribute("href"))
/** The buttons, not the toggles, whose words are `label`. */
const buttons = (label: string) =>
  screen
    .queryAllByRole<HTMLButtonElement>("button")
    .filter((el) => !el.hasAttribute("aria-pressed") && words(el) === label)
const button = (label: string): HTMLButtonElement | undefined => buttons(label)[0]
/** The report's test results, by name. */
const results = () =>
  screen.queryAllByTestId("scenario-result").map((li) => li.querySelector("strong")?.textContent)
/** The report's findings' cards: those outside a test result. */
const findingCards = () =>
  screen
    .queryAllByRole("region", { name: "Why this did not pass" })
    .filter((card) => !card.closest('[data-testid="scenario-result"]'))
/** Presses a library toggle (the report's filters). */
const press = (label: string) =>
  user.click(
    defined(
      screen
        .getAllByRole("button")
        .find((el) => el.hasAttribute("aria-pressed") && words(el) === label),
      `pressed button ${label}`,
    ),
  )

describe("diagnosis card controls and route rendering", () => {
  beforeEach(() => {
    host = {
      nameOf: (node) =>
        ({ confirm: "Confirm restart", restarted: "Restart complete", end: "Cancelled" })[node] ??
        "Card",
      canvasLink: () => "/canvas?focus=confirm",
      editTest: vi.fn(),
      updateExpectation: vi.fn().mockResolvedValue(undefined),
      editCustomer: vi.fn(),
      rerun: vi.fn().mockResolvedValue(undefined),
      rerunLabel: "Re-run this test",
    }
    // Copying goes to user-event's clipboard, read back with navigator.clipboard.readText().
    user = userEvent.setup()
  })
  it("shows plain labels, location, expected/actual results and both route branches, using card names", () => {
    render()
    const text = cardWords()

    expect(text).toContain("Where: entry 3 — customer message · card ‘Confirm restart’")
    expect(text).toContain("Restart complete")
    expect(text).toContain("Cancelled")
    expect(text).not.toContain("EXPECTATION_MISMATCH")
    expect(routeStates()).toEqual(["diverged", "taken-off-plan"])
    expect(document.querySelectorAll("details")).toHaveLength(2)
  })
  it("renders a headline that equals why only once", () => {
    const value = diagnosis()

    value.headline = value.why = "The restart response was missing."
    show({ diagnosis: value, host })
    expect(cardWords().split(value.headline)).toHaveLength(2)
  })
  it("shows both reads and maps splitting to real customer and test editing actions", async () => {
    const value = diagnosis("CREATE_TEST_DATA")

    value.category = "DATA_CHANGES_MID_RUN"
    value.outcome = "UNDRIVABLE"
    value.headline = "Get outstanding needs different data mid-run."
    value.why =
      "At the earlier read, Get outstanding finds exactly 1 record; at the later read, Get outstanding finds no records. One fixed fixture cannot meet both."
    value.fixes[0] = {
      action: "CREATE_TEST_DATA",
      title: "Split the test",
      detail: "Split at Get outstanding and give each test a separate customer.",
      target: { node: "confirm" },
    }
    value.fixes.push({
      action: "EDIT_TEST_DATA",
      title: "Change the test data mid-run",
      detail: "Mid-run fixture swaps are not supported yet.",
      target: {},
    })
    const redraw = show({ diagnosis: value, host })

    expect(cardWords()).toContain("The route needs different data on a later read")
    expect(cardWords()).toContain(value.why)
    expect(cardWords()).toContain("Split the test")
    expect(cardWords()).toContain("Mid-run fixture swaps are not supported yet.")
    await user.click(defined(button("Create test data"), "button Create test data"))
    expect(host.editCustomer).toHaveBeenCalledWith(value.fixes[0])
    await user.click(defined(button("Edit test"), "button Edit test"))
    expect(host.editTest).toHaveBeenCalledWith(value.fixes[0])
    await user.click(defined(button("Edit test data"), "button Edit test data"))
    expect(host.editCustomer).toHaveBeenCalledWith(value.fixes[1])
    redraw({ diagnosis: value })
    expect(button("Edit test")).toBeUndefined()
    value.fixes.push({
      action: "EDIT_TEST",
      title: "Split manually",
      detail: "Use two scripts.",
      target: {},
    })
    redraw({ diagnosis: value, host })
    expect(buttons("Edit test")).toHaveLength(1)
  })
  it("uses plain check words and the real engine no-reply value in the evidence table and copied details", async () => {
    const value = diagnosis()

    value.evidence.checks = [
      { check: "SAYS", expected: "Restart ready", actual: "replies none" },
      { check: "cursor", expected: "confirm", actual: "restarted" },
    ]
    show({ diagnosis: value, host })
    const table = words(screen.getByRole("table"))

    expect(table).toContain("Reply contains Restart ready No reply")
    expect(table).toContain("Current card")
    expect(table).not.toContain("replies none")
    await user.click(defined(button("Copy details"), "button Copy details"))
    expect(await navigator.clipboard.readText()).toContain(
      'Reply contains: expected "Restart ready", got No reply',
    )
  })
  it.each([
    [
      "UNEXPECTED_END",
      "The conversation ended unexpectedly",
      "Confirm restart ended before the next customer answer.",
      "Check its ending and connect the intended next card.",
    ],
    [
      "ACTION_REFUSED",
      "An action was refused",
      "The restart action at Confirm restart was refused.",
      "Check the required inputs and add a refusal exit.",
    ],
  ] as const)(
    "renders %s with plain words and an actionable workflow fix",
    (category, heading, headline, detail) => {
      const value = diagnosis("EDIT_WORKFLOW")

      value.category = category
      value.blame = "WORKFLOW"
      value.headline = value.why = headline
      value.fixes = [
        {
          action: "EDIT_WORKFLOW",
          title: "Check Confirm restart",
          detail,
          target: { node: "confirm" },
        },
      ]
      show({ diagnosis: value, host })
      const text = cardWords()

      expect(text).toContain(heading)
      expect(text.split(headline)).toHaveLength(2)
      expect(text).toContain(detail)
      expect(text).not.toContain(category)
      expect(linkTargets()[0]).toBe("/canvas?focus=confirm")
    },
  )
  it("offers one entry edit when engine fixes target the same entry", () => {
    const value = diagnosis("UPDATE_EXPECTATION")

    value.fixes.push({ ...value.fixes[0], action: "EDIT_WORKFLOW" })
    show({ diagnosis: value, host })

    expect(buttons("Edit test at entry 3")).toHaveLength(1)
  })
  it.each([
    ["EDIT_TEST", "Edit test at entry 3", "editTest"],
    ["UPDATE_EXPECTATION", "Use the actual result", "updateExpectation"],
    ["EDIT_TEST_DATA", "Edit test data", "editCustomer"],
    ["CREATE_TEST_DATA", "Create test data", "editCustomer"],
    ["RERUN", "Re-run this test", "rerun"],
  ] as const)("dispatches %s to its host", async (action, label, handler) => {
    render(action)
    await user.click(defined(button(label), `button ${label}`))
    expect(host[handler]).toHaveBeenCalledOnce()

    if (handler !== "rerun") expect(host[handler]).toHaveBeenCalledWith(diagnosis(action).fixes[0])
  })
  it("links workflow fixes and the always-present canvas action to the host route", () => {
    render("EDIT_WORKFLOW")
    expect(linkTargets()).toEqual(["/canvas?focus=confirm"])
  })
  it("labels explicit removal and dispatches it through the expectation save handler", async () => {
    const value = diagnosis("UPDATE_EXPECTATION")

    value.fixes[0].target = { check: "says", entry_index: 2, remove_check: true }
    const redraw = show({ diagnosis: value, host })

    await user.click(defined(button("Remove this check"), "button Remove this check"))
    expect(host.updateExpectation).toHaveBeenCalledWith(value.fixes[0])
    host.expectationDisabled = () => "This check could not be uniquely found."
    redraw({ diagnosis: value, host })
    const remove = defined(button("Remove this check"), "button Remove this check")

    expect(remove.disabled).toBe(true)
    expect(remove.title).toBe("This check could not be uniquely found.")
  })
  it("disables an unsafe expectation with an explanation and offers entry editing", () => {
    host.expectationDisabled = () => "Edit this check manually."
    render("UPDATE_EXPECTATION")
    const use = defined(button("Use the actual result"), "button Use the actual result")

    expect(use.disabled).toBe(true)
    expect(use.title).toBe("Edit this check manually.")
    expect(button("Edit test at entry 3")).toBeDefined()
  })
  it("shows configuration as instruction, copies bug reports and details, and reruns every failing result", async () => {
    const configure = diagnosis("CONFIGURE")

    configure.fixes[0].target.setting = "GOOGLE_API_KEY"
    show({ diagnosis: configure, host })
    expect(cardWords()).toContain("Ask your administrator to check")
    cleanup()
    render("CONFIGURE")
    expect(button("Check setup")).toBeUndefined()
    cleanup()
    render("REPORT_BUG")
    await user.click(defined(button("Copy bug report"), "button Copy bug report"))
    expect(await navigator.clipboard.readText()).toContain("Engine problem")
    cleanup()
    render()
    await user.click(defined(button("Copy details"), "button Copy details"))
    expect(await navigator.clipboard.readText()).toContain("The ending did not match")
    cleanup()
    render("EDIT_TEST", true)
    await user.click(defined(button("Re-run this test"), "button Re-run this test"))
    expect(host.rerun).toHaveBeenCalledOnce()
  })
  it.each(["ERROR", "FAILED"] as const)(
    "explains an unfinished %s check without claiming there are no problems",
    (status) => {
      const run = checkRun({
        kind: "GATE",
        status,
        report: checkReport({ error: "Customer data could not load", scenarios: [] }),
      })
      const { rerender } = renderWithApi(<CheckRunView run={run} />)
      const text = words(screen.getByTestId("check-run"))

      expect(text).toContain("The check could not finish: Customer data could not load")
      expect(text).not.toContain("No problems need attention")
      rerender(<CheckRunView run={{ ...run, report: null }} />)
      expect(words(screen.getByTestId("check-run"))).toContain("The check could not finish")
    },
  )
  it("filters scenario results and findings by responsibility and category and resets", async () => {
    const workflowBlamed = reportDiagnosis({ blame: "WORKFLOW", category: "NO_OUTCOME" })
    const run = checkRun({
      kind: "GATE",
      status: "FAILED",
      report: checkReport({
        scenarios: [
          scenarioReport({ id: "one", status: "FAILED", diagnosis: reportDiagnosis() }),
          scenarioReport({ id: "two", status: "FAILED", diagnosis: workflowBlamed }),
        ],
        findings: [
          {
            kind: "NO_OUTCOME",
            node: null,
            path_id: null,
            message: "No ending",
            diagnosis: workflowBlamed,
          },
        ],
      }),
    })

    renderWithApi(<CheckRunView run={run} />)

    expect(results()).toEqual(["one", "two"])
    await press("Workflow needs a change (2)")
    expect(results()).toEqual(["two"])
    await press("The result did not match the test (1)")
    expect(results()).toEqual([])
    expect(findingCards()).toHaveLength(0)
    await press("All results")
    expect(results()).toEqual(["one", "two"])
    expect(findingCards()).toHaveLength(1)
  })
  it("deduplicates category, headline and explanation and keeps one location line", () => {
    const d = diagnosis()

    d.headline = "The result did not match the test"
    d.why = d.headline
    show({ diagnosis: d, host })
    const text = cardWords()

    expect(text.split(d.headline)).toHaveLength(2)
    expect(text).not.toContain("At entry")
    expect(text).toContain("Where: entry 3")
  })
  it("windows a never-run route at its blocked edge, expands it and offers dismissal", async () => {
    const d = diagnosis("EDIT_WORKFLOW")

    host.nameOf = (node) => node
    d.category = "CONTRADICTORY_CONDITIONS"
    d.route = {
      planned: Array.from({ length: 20 }, (_, i) => `n${i}->n${i + 1}:next`),
      taken: [],
      diverged_at: 15,
    }
    host.dismiss = vi.fn().mockResolvedValue(undefined)
    show({ diagnosis: d, host })

    expect(cardWords()).toContain("Planned route")
    expect(cardWords()).not.toContain("Planned, not taken")
    expect(routeStates()).toHaveLength(8)
    expect(cardWords()).toContain("n15")
    await user.click(defined(button("Show all 20"), "button Show all 20"))
    expect(routeStates()).toHaveLength(20)
    await user.click(defined(button("Ignore this route"), "button Ignore this route"))
    expect(host.dismiss).toHaveBeenCalledOnce()
  })
})
