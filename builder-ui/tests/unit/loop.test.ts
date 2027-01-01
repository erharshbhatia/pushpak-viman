/**
 * The "try → test → go live" loop in plain words:
 * - save as test: a scenario from a test chat (customer, start, says and taps, updates, clock
 *   jumps, the ending and write counts from the final state), with event keys derived;
 * - the three-way merge of a draft save conflict (non-overlapping edits merge; overlaps ask);
 * - default scenarios and entries that never fail by themselves;
 * - described test customers filtered to the workflow, and the default customer;
 * - the chat's plain state and failure (`failure`, with the traversal fallback);
 * - plain check-report sentences and transcripts; the Go live checklist; versions; history;
 * - task-first help search ("go live"); replaying a chat on a new version.
 */
import { describe, expect, it } from "vitest"

import {
  graphTitle,
  humanize,
  nodeName,
  outcomeLabel,
  personName,
} from "@/entities/flow/model/names"
import { NOTE_MAX, noteOf, noteToSend } from "@/entities/release/model/notes"
import {
  customerText,
  defaultCustomer,
  describedCustomers,
  shownCustomers,
  workflowCoverage,
} from "@/entities/scenario/model/customers"
import { buttonIdOf, matchChoice } from "@/entities/scenario/model/recording"
import { ENTRY_KINDS, newEntry, newScenario } from "@/entities/scenario/model/scenario"
import { versionGroup } from "@/entities/version"
import {
  failureStep,
  parseFailure,
  plainLine,
  plainSentence,
  scriptTranscript,
} from "@/features/check-run/model/plain-report"
import { HELP_TOPICS } from "@/features/help/model/content"
import {
  eventKeyFor,
  framePath,
  scenarioFromChat,
  scenarioIdFor,
  writeCounts,
} from "@/features/test-from-chat"
import type { ChatMessage } from "@/pages/chat/api/chat"
import {
  chatState,
  failureOf,
  latestTraversalId,
  readFailure,
} from "@/pages/chat/model/chat-status"
import { replayActions, type ReplayApi } from "@/pages/chat/model/replay"
import { endingOf, openingTexts, suggestedName } from "@/pages/chat/model/save-as-test"
import { foldSaves, eventWords } from "@/pages/detail/model/history"
import { undoTarget } from "@/pages/detail/model/versions"
import { changesText, problemsItem, testsItem } from "@/pages/draft/model/go-live"
import { describeConflict, mergeCopies } from "@/pages/draft/model/merge"
import { entryFits } from "@/pages/draft/model/tests/forms"
import { buildIndex, search } from "@/pages/help/model/search"
import type {
  CheckRun,
  GraphEvent,
  PreviewEvent,
  PreviewFailure,
  PreviewTraversal,
  PreviewTurnSend,
} from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import {
  checkReport,
  checkRun,
  graphEvent,
  graphOverview,
  previewOptions,
  previewSession,
  scenarioReport,
  versionSummary,
} from "./support/dto-factories"
import { objectAt, textAt } from "./support/json"

/** A support workflow (generic words: a ticket raised, then status updates). */
const SPEC: JsonObject = {
  graph: { id: "raise_ticket", kind: "ROOT", title: "Raise a ticket", connectors: ["crm"] },
  intents: [{ id: "RAISE_TICKET", examples: { en: ["my service is down", "nothing works"] } }],
  nodes: {
    identify: { type: "SUBGRAPH", graph: "find_account@1", edges: { FOUND: "check" } },
    check: { type: "FETCH", calls: { c: { tool: "crm.check_ticket" } }, edges: { next: "raise" } },
    raise: {
      type: "ACT",
      tool: "crm.create_ticket",
      correlate: { source: "ticket", key: "result.ticket_no" },
      edges: { confirmed: "wait_update" },
    },
    wait_update: {
      type: "WAIT_EVENT",
      title: "Wait for the ticket update",
      source: "ticket",
      key: "ctx.ticket.ticket_no",
      edges: { next: "done" },
    },
    done: { type: "COMPLETE", outcome: "TICKET_RAISED" },
  },
}

function message(partial: Partial<ChatMessage> & { id: string }): ChatMessage {
  return { direction: "out", at: "2026-10-04T10:00:00Z", text: "", ...partial }
}

function failureOut(over: Partial<PreviewFailure> = {}): PreviewFailure {
  return {
    node_id: "tell",
    reason_code: "ENGINE_ERROR",
    message: "Something failed.",
    graph: "raise_ticket@1",
    target_ref: null,
    node_type: "RESPOND",
    traversal_id: "t1",
    detail: "",
    at: "",
    ...over,
  }
}

function traversal(
  over: Partial<PreviewTraversal["traversal"]> = {},
  extra: Partial<PreviewTraversal> = {},
): PreviewTraversal {
  return {
    traversal: {
      id: "t1",
      graph: "raise_ticket@1",
      status: "COMPLETED",
      cursor: "done",
      frames: [{ graph: "raise_ticket@1", cursor: "done" }],
      outcome: "TICKET_RAISED",
      ...over,
    },
    visits: [],
    tool_calls: [
      {
        tool: "crm.check_ticket",
        node_id: "check",
        visit_seq: 1,
        op_class: "READ",
        status: "OK",
        outcome: null,
        at: "",
        latency_ms: 1,
        mock: true,
      },
      {
        tool: "crm.create_ticket",
        node_id: "raise",
        visit_seq: 2,
        op_class: "WRITE_UNSAFE",
        status: "CONFIRMED",
        outcome: null,
        at: "",
        latency_ms: 1,
        mock: true,
      },
    ],
    decisions: [],
    model_calls: [],
    ...extra,
  }
}

describe("plain names", () => {
  it("turns codes and ids into words and keeps a node title", () => {
    expect(humanize("TICKET_RAISED")).toBe("Ticket raised")
    expect(humanize("crm.create_ticket")).toBe("Create ticket")
    expect(nodeName("find_account/confirm_account")).toBe("Confirm account")
    expect(nodeName("wait_update", objectAt(SPEC.nodes, "nodes").wait_update)).toBe(
      "Wait for the ticket update",
    )
    expect(outcomeLabel("TICKET_RAISED")).toBe("Ticket raised")
    expect(graphTitle([{ graph_id: "g", title: "Restart an instance" }], "g@3")).toBe(
      "Restart an instance",
    )
    expect(personName("local")).toBeNull()
    expect(personName("worker:host:1:abc")).toBeNull()
    expect(personName("asha")).toBe("asha")
  })
})

describe("save as test", () => {
  const chat = {
    name: "Ticket raised and resolved",
    existing: [{ id: "ticket_raised_and_resolved" }],
    channel: "web",
    fixture: "tk_ticket_raised",
    userKey: "5550100001",
    opening: ["my service is down"],
    actions: [
      { kind: "taps" as const, button: "yes", label: "Yes" },
      { kind: "event" as const, source: "ticket", status: "ENGINEER_ASSIGNED" },
      { kind: "clock" as const, advance: "1h" },
      { kind: "event" as const, source: "ticket", status: "RESOLVED" },
    ],
    ending: endingOf(traversal()),
    spec: SPEC,
  }

  it("builds the scenario from the chat: customer, start, turns, updates, clock jumps and the ending", () => {
    const built = scenarioFromChat(chat)

    expect(built).toEqual({
      ok: true,
      scenario: {
        id: "ticket_raised_and_resolved_2",
        title: "Ticket raised and resolved",
        fixture: "tk_ticket_raised",
        contact: { channel: "WEB", mobile: "5550100001" },
        script: [
          { user: "my service is down" },
          { user: { button: "yes" } },
          { event: { source: "ticket", key: "$ticket.ticket_no", status: "ENGINEER_ASSIGNED" } },
          { advance: "1h" },
          { event: { source: "ticket", key: "$ticket.ticket_no", status: "RESOLVED" } },
        ],
        assert: { outcome: "TICKET_RAISED", tool_calls: { "crm.create_ticket": 1 } },
      },
    })
  })

  it("ends with where the chat waits when it did not finish, at the frame path", () => {
    const ending = endingOf(
      traversal({
        status: "AWAITING_INPUT",
        outcome: null,
        cursor: "confirm_account",
        frames: [
          { graph: "raise_ticket@1", cursor: "identify" },
          { graph: "find_account@1", cursor: "confirm_account" },
        ],
      }),
    )

    expect(ending.cursor).toBe("find_account/confirm_account")
    const built = scenarioFromChat({ ...chat, actions: [], ending })

    expect(built.ok && built.scenario.script).toEqual([
      { user: "my service is down" },
      { expect: { status: "AWAITING_INPUT", cursor: "find_account/confirm_account" } },
    ])
    expect(built.ok && built.scenario.assert).toEqual({ tool_calls: { "crm.create_ticket": 1 } })
  })

  it("keeps a stored customer reference when saving a chat as a test", () => {
    const built = scenarioFromChat({ ...chat, fixture: { ref: "stored-customer" } })

    expect(built.ok && built.scenario.fixture).toEqual({ ref: "stored-customer" })
  })

  it("refuses an empty chat and an empty name, in plain words", () => {
    expect(scenarioFromChat({ ...chat, name: " " })).toEqual({
      ok: false,
      reason: "Give the test a name.",
    })
    const empty = scenarioFromChat({ ...chat, opening: [], actions: [] })

    expect(empty.ok).toBe(false)
  })

  it("derives the parts it needs: ids, event keys, frame paths, write counts, button ids, opening words", () => {
    expect(scenarioIdFor("1st test!", [])).toBe("test_1st_test")
    expect(eventKeyFor({ spec: SPEC, source: "ticket" })).toBe("$ticket.ticket_no")
    expect(eventKeyFor({ spec: SPEC, source: "other" })).toBeNull()
    expect(framePath([{ graph: "r@1", cursor: "x" }], "x")).toBe("x")
    expect(writeCounts(traversal().tool_calls)).toEqual({ "crm.create_ticket": 1 })
    expect(buttonIdOf("re1:01a1:confirm_one:yes")).toBe("yes")
    expect(buttonIdOf("RAISE_TICKET")).toBe("RAISE_TICKET")
    const choices = [
      { label: "Yes", payload: "re1:t2:confirm_one:yes" },
      { label: "No", payload: "re1:t2:confirm_one:no" },
    ]

    expect(matchChoice(choices, { button: "no", label: "No" })?.payload).toBe(
      "re1:t2:confirm_one:no",
    )
    expect(matchChoice(choices, { button: "other", label: "yes" })?.payload).toBe(
      "re1:t2:confirm_one:yes",
    )
    const messages = [
      message({ id: "1", text: "Hello!" }),
      message({
        id: "2",
        direction: "in",
        text: "my service is down",
        message_id: "preview:start-1",
      }),
      message({ id: "3", direction: "in", text: "typed", message_id: "ui-1" }),
    ]

    expect(openingTexts(messages)).toEqual(["my service is down"])
    expect(suggestedName(traversal())).toBe("Ticket raised")
  })
})

describe("three-way merge of a save conflict", () => {
  const base = {
    spec: {
      graph: { id: "g", title: "T" },
      nodes: { a: { type: "RESPOND", message: "m1" }, b: { type: "RESPOND", message: "m2" } },
    },
    layout: { a: { x: 0, y: 0 } },
    scenarios: [{ id: "S1", title: "one" }],
  }

  it("keeps both sides when they changed different fields, nodes and tests", () => {
    const mine = {
      ...base,
      spec: {
        ...base.spec,
        nodes: { ...base.spec.nodes, a: { type: "RESPOND", message: "mine" } },
      },
      scenarios: [...base.scenarios, { id: "S2", title: "mine" }],
    }
    const theirs = {
      ...base,
      spec: {
        graph: { id: "g", title: "Their title" },
        nodes: {
          ...base.spec.nodes,
          b: { type: "RESPOND", message: "theirs" },
          c: { type: "COMPLETE" },
        },
      },
      scenarios: [{ id: "S1", title: "their one" }],
    }
    const merged = mergeCopies({ base, mine, theirs })

    expect(merged.conflicts).toEqual([])
    expect(merged.mine.spec).toEqual({
      graph: { id: "g", title: "Their title" },
      nodes: {
        a: { type: "RESPOND", message: "mine" },
        b: { type: "RESPOND", message: "theirs" },
        c: { type: "COMPLETE" },
      },
    })
    expect(merged.mine.scenarios).toEqual([
      { id: "S1", title: "their one" },
      { id: "S2", title: "mine" },
    ])
  })

  it("asks only about fields both changed differently, with both resolutions ready", () => {
    const mine = {
      ...base,
      spec: {
        ...base.spec,
        nodes: { ...base.spec.nodes, a: { type: "RESPOND", message: "mine" } },
      },
    }
    const theirs = {
      ...base,
      spec: {
        ...base.spec,
        nodes: { ...base.spec.nodes, a: { type: "RESPOND", message: "theirs" } },
      },
    }
    const merged = mergeCopies({ base, mine, theirs })

    expect(merged.conflicts).toEqual(["spec.nodes.a.message"])
    expect(objectAt(merged.mine.spec.nodes, "nodes").a).toEqual({
      type: "RESPOND",
      message: "mine",
    })
    expect(objectAt(merged.theirs.spec.nodes, "nodes").a).toEqual({
      type: "RESPOND",
      message: "theirs",
    })
    expect(describeConflict("spec.nodes.tell_ticket.message")).toBe(
      "the step ‘Tell ticket’ (message)",
    )
  })

  it("takes a deletion on one side, and the author’s positions on a layout clash without asking", () => {
    const mine = { ...base, layout: { a: { x: 5, y: 5 } } }
    const theirs = {
      ...base,
      layout: { a: { x: 9, y: 9 } },
      spec: { ...base.spec, nodes: { a: base.spec.nodes.a } },
    }
    const merged = mergeCopies({ base, mine, theirs })

    expect(merged.conflicts).toEqual([])
    expect(merged.mine.layout).toEqual({ a: { x: 5, y: 5 } })
    expect(Object.keys(objectAt(merged.mine.spec.nodes, "nodes"))).toEqual(["a"])
  })
})

describe("default scenarios", () => {
  it("a new test is never seeded with a greeting and a status check", () => {
    expect(newScenario({ existing: [] })).toEqual({ id: "new_test", title: "New test", script: [] })
    expect(newScenario({ existing: [{ id: "new_test" }], spec: SPEC })).toEqual({
      id: "new_test_2",
      title: "New test",
      script: [{ user: "my service is down" }],
    })
  })

  it("a new check checks nothing, and a new update has no empty key", () => {
    expect(newEntry("expect")).toEqual({ expect: {} })
    expect(newEntry("event")).toEqual({ event: { source: "" } })
    expect(newEntry("event", { eventSource: "ticket", eventKey: "$ticket.ticket_no" })).toEqual({
      event: { source: "ticket", key: "$ticket.ticket_no" },
    })

    for (const kind of ENTRY_KINDS) expect(entryFits(newEntry(kind))).toBe(true)
  })
})

describe("described test customers", () => {
  const options = previewOptions({
    fixtures: [
      {
        id: "gi_one",
        title: "One account with one instance.",
        covers: { intents: ["RESTART_INSTANCE"], tools: ["instances.restart"] },
      },
      {
        id: "tk_raised",
        title: "raw title",
        summary: "Service is down, nothing else going on.",
        covers: { intents: [], tools: ["crm.create_ticket"] },
      },
      { id: "old", title: "A fixture that says nothing about what it covers." },
    ],
    customers: [
      { fixture: "gi_one", user_key: "5550100002", label: "Asha" },
      { fixture: "tk_raised", user_key: "5550100001", label: "Ravi" },
      { fixture: "old", user_key: "5550100003", label: "Old one" },
    ],
  })

  it("describes each customer by name and situation, relevant ones first, never by key", () => {
    expect(workflowCoverage(SPEC).has("crm.create_ticket")).toBe(true)
    const all = describedCustomers(options, SPEC)

    expect(all.map((c) => [c.name, c.relevant])).toEqual([
      ["Ravi", true],
      ["Old one", null],
      ["Asha", false],
    ])
    expect(customerText(defined(all[0], "first customer"))).toBe(
      "Ravi — Service is down, nothing else going on.",
    )
    expect(customerText(defined(all[1], "second customer"))).not.toContain("5550100003")
    expect(shownCustomers(all, false).map((c) => c.name)).toEqual(["Ravi"])
    expect(shownCustomers(all, true)).toHaveLength(3)
    expect(defaultCustomer(all)?.fixture).toBe("tk_raised")
  })

  it("without covers, or with nothing in it, lists everyone and picks no default", () => {
    const bare = { ...options, fixtures: options.fixtures.map(({ id, title }) => ({ id, title })) }
    const all = describedCustomers(bare, SPEC)

    expect(all.every((c) => c.relevant === null)).toBe(true)
    expect(defaultCustomer(all)).toBeNull()
    expect(shownCustomers(all, false)).toHaveLength(3)
  })
})

describe("the chat’s plain state", () => {
  it("reads waiting, finished and the check's failure, and falls back to the failed visit", () => {
    expect(
      chatState({
        report: traversal({ status: "AWAITING_INPUT", outcome: null, cursor: "ask" }),
        failure: null,
      }).kind,
    ).toBe("customer")
    const waiting = chatState({
      report: traversal({
        status: "WAITING_EVENT",
        outcome: null,
        cursor: "wait_update",
        frames: [{ graph: "raise_ticket@1", cursor: "wait_update" }],
      }),
      failure: null,
      sourceOf: ({ nodeId: node }) =>
        textAt(objectAt(objectAt(SPEC.nodes, "nodes")[node], node).source, "source"),
    })

    expect(waiting).toEqual({
      kind: "event",
      graph: "raise_ticket@1",
      nodeId: "wait_update",
      source: "ticket",
    })
    expect(chatState({ report: traversal(), failure: null })).toEqual({
      kind: "finished",
      outcome: "TICKET_RAISED",
    })
    const failedVisit = traversal(
      { status: "FAILED", outcome: null, cursor: "tell" },
      {
        visits: [
          {
            seq: 1,
            depth: 0,
            graph: "raise_ticket@1",
            node_id: "tell",
            node_type: "RESPOND",
            status: "FAILED",
            edge_label: null,
            to_node_id: null,
            started_at: "",
            ended_at: "",
            messages_sent: 0,
          },
        ],
      },
    )

    expect(chatState({ report: failedVisit, failure: null })).toEqual({
      kind: "failed",
      nodeId: "tell",
      graph: "raise_ticket@1",
      reason: null,
    })
    const reason = readFailure(
      failureOut({ message: "The message could not be written.", node_id: "tell" }),
    )

    expect(chatState({ report: failedVisit, failure: reason })).toMatchObject({
      kind: "failed",
      nodeId: "tell",
      reason: "The message could not be written.",
    })
    expect(chatState({ report: null, failure: null }).kind).toBe("none")
  })

  it("reads the engine's failure from the traversal report, else the session, and the newest traversal", () => {
    const messages = [
      message({ id: "1", meta: { source: "turn", traversal_id: "t1" } }),
      message({ id: "2", meta: { source: "system" } }),
    ]

    expect(latestTraversalId(messages)).toBe("t1")
    const onReport = traversal(
      { status: "FAILED", failure: failureOut({ message: "It broke at the check." }) },
      {},
    )
    const session = previewSession({ failure: failureOut({ message: "Session-wide." }) })

    expect(failureOf(session, onReport)?.reason).toBe("It broke at the check.")
    expect(failureOf(session, traversal())?.reason).toBe("Session-wide.")
    expect(failureOf(session, null)).toMatchObject({
      reason: "Session-wide.",
      code: "ENGINE_ERROR",
      nodeId: "tell",
    })
    expect(failureOf(null, null)).toBeNull()
    expect(readFailure(null)).toBeNull()
    expect(readFailure(failureOut({ message: "", node_id: "" }))).toBeNull()
  })
})

const line = (kind: string, text: string, nodes?: string[]) => ({
  kind,
  text,
  entryIndex: 0,
  nodes,
})

describe("plain check report", () => {
  it("words the engine's transcript lines without ids, keys or codes", () => {
    const names: Record<string, string> = {
      check: "Check ticket",
      "find_account/confirm_account": "Confirm account",
    }
    const nameOf = (p: string) => names[p] ?? p

    expect(plainLine(line("user", "I want to report"))).toBe("Customer says “I want to report”")
    expect(plainLine(line("user", "[button: yes]"))).toBe("Customer taps ‘Yes’")
    expect(plainLine(line("visits", "x", ["find_account/confirm_account", "check"]), nameOf)).toBe(
      "Went through ‘Confirm account’ → ‘Check ticket’",
    )
    expect(plainLine(line("event", "instance_operation OP26 SUCCEEDED"))).toBe(
      "Update from Instance operation: succeeded",
    )
    expect(plainLine(line("contact", "WEB 5550100001"))).not.toContain("5550100001")
    expect(plainLine(line("assert", "ok"))).toBe("Final check passed")
    const failed = plainLine(
      line("assert", "FAILED outcome: expected TICKET_OPENED, got NOT_OPENED"),
    )

    expect(failed).toBe(
      "The workflow should end with ‘Ticket opened’, but it ended with ‘Not opened’.",
    )
  })

  const script: JsonValue[] = [
    { user: "hello" },
    { expect: { status: "AWAITING_INPUT", cursor: "find_account/confirm_account" } },
    { user: { button: "yes" } },
  ]

  it("says what went wrong in a sentence instead of the engine’s text", () => {
    const f = parseFailure("script[1]: status: expected AWAITING_INPUT, got none")

    expect(f).toMatchObject({
      entryIndex: 1,
      check: "status",
      expected: "AWAITING_INPUT",
      actual: "none",
    })
    expect(plainSentence(f)).toBe(
      "The bot should be waiting for the customer to answer, but the conversation was not in a workflow (it had not started one, or had already finished).",
    )
    expect(
      plainSentence(parseFailure("script[4]: cursor: expected wait_update, got tell_update")),
    ).toBe("The conversation should be at ‘Wait update’, but it was at ‘Tell update’.")
    expect(
      plainSentence(parseFailure("script[2]: says: expected 'Ticket number', got replies ['Hi']")),
    ).toBe("The bot should have said “Ticket number”, but it did not.")
    expect(plainSentence(parseFailure("outcome: expected TICKET_RAISED, got none"))).toBe(
      "The workflow should end with ‘Ticket raised’, but it did not finish.",
    )
    expect(plainSentence(parseFailure("tool_calls.crm.create_ticket: expected 1, got 2"))).toBe(
      "‘Create ticket’ should run once, but it ran 2 times.",
    )
    expect(plainSentence(parseFailure("harness error: boom"))).toBe("Harness error: boom.")
  })

  it("shows the test as a transcript with the failing entry and the step to open", () => {
    const lines = scriptTranscript(script)

    expect(lines.map((l) => l.text)).toEqual([
      "Customer says “hello”",
      "Bot should be waiting for the customer to answer, at ‘Confirm account’",
      "Customer taps ‘Yes’",
    ])
    expect(
      failureStep(parseFailure("script[1]: status: expected AWAITING_INPUT, got none"), script),
    ).toBe("find_account/confirm_account")
    expect(failureStep(parseFailure("script[1]: cursor: expected a, got b"), script)).toBe("b")
  })
})

const e = (kind: GraphEvent["kind"], version: number | null = null): GraphEvent =>
  graphEvent(kind, { version })

describe("go live", () => {
  const saved = [{ id: "one" }, { id: "two" }]
  const run = (status: CheckRun["status"], revision = 4) =>
    checkRun({
      kind: "GATE",
      draft_revision: revision,
      status,
      report: checkReport({
        scenarios: saved.map((s) => scenarioReport({ ...s, status: "PASSED" })),
      }),
      requested_at: "",
    })

  it("a plain checklist: works in tests, no problems, what changes", () => {
    expect(testsItem({ saved: [], run: null, revision: 4 })).toMatchObject({
      state: "todo",
      action: "save-a-test",
    })
    expect(testsItem({ saved, run: null, revision: 4 })).toMatchObject({
      state: "todo",
      action: "run-tests",
    })
    expect(testsItem({ saved, run: run("PASSED", 3), revision: 4 })).toMatchObject({
      state: "todo",
      action: "run-tests",
    })
    expect(testsItem({ saved, run: run("PASSED"), revision: 4 })).toEqual({
      state: "ok",
      text: "Works in tests: 2 tests pass.",
      action: null,
    })
    expect(testsItem({ saved, run: run("FAILED"), revision: 4 })).toMatchObject({
      state: "todo",
      action: "see-results",
    })
    expect(problemsItem(0).state).toBe("ok")
    expect(problemsItem(2).text).toBe("2 problems to fix first.")
    expect(changesText({ counts: null, otherChanges: false })).toBe("This is the first version.")
    expect(changesText({ counts: { added: 1, removed: 0, changed: 2 }, otherChanges: true })).toBe(
      "2 cards changed, 1 added; settings or messages changed.",
    )
    // The changes are named when known.
    expect(
      changesText({
        counts: { added: 0, removed: 0, changed: 0 },
        otherChanges: true,
        named: ["The message in ‘Tell ticket number’ changed"],
      }),
    ).toBe("The message in ‘Tell ticket number’ changed.")
  })

  it("sends a trimmed change note (or none) and reads the one the engine stored", () => {
    expect(noteToSend("  Clearer ticket message  ")).toBe("Clearer ticket message")
    expect(noteToSend("   ")).toBeNull()
    expect(noteToSend(undefined)).toBeNull()
    expect(noteToSend("x".repeat(NOTE_MAX + 20))).toHaveLength(NOTE_MAX)
    expect(noteOf({ note: "Fixed the ending" })).toBe("Fixed the ending")
    expect(noteOf({ note: null })).toBeNull()
  })

  it("versions as Live / Ready / Previous, and undo goes back to the version live before", () => {
    const graph = graphOverview({
      graph_id: "g",
      active: 3,
      kind: "ROOT",
      versions: [
        versionSummary(1),
        versionSummary(2, "RETIRED"),
        versionSummary(3),
        versionSummary(4),
      ],
    })

    expect(undoTarget(graph)).toBe(1)
    expect(versionGroup(graph, { version: 3, status: "PUBLISHED" })).toBe("live")
    expect(versionGroup(graph, { version: 4, status: "PUBLISHED" })).toBe("ready")
    expect(versionGroup(graph, { version: 1, status: "PUBLISHED" })).toBe("previous")
    expect(versionGroup(graph, { version: 2, status: "RETIRED" })).toBe("retired")
    expect(undoTarget({ active: null, versions: [] })).toBeNull()
  })

  it("history in plain words, with draft saves folded", () => {
    const lines = foldSaves([
      e("ACTIVATED", 2),
      e("DRAFT_SAVED"),
      e("DRAFT_SAVED"),
      e("DRAFT_SAVED"),
      e("PUBLISHED", 2),
    ])

    expect(lines.map((l) => [l.first.kind, l.count])).toEqual([
      ["ACTIVATED", 1],
      ["DRAFT_SAVED", 3],
      ["PUBLISHED", 1],
    ])
    expect(eventWords(e("ACTIVATED", 2))).toBe("made version 2 live")
  })
})

describe("task-first help", () => {
  it('search finds the Go live guide for "go live" and the undo guide for "roll back"', () => {
    const index = buildIndex(HELP_TOPICS)

    expect(search({ index, query: "go live" })[0]?.ref).toEqual({
      topic: "tasks",
      anchor: "golive",
    })
    expect(search({ index, query: "undo a release" })[0]?.ref).toEqual({
      topic: "tasks",
      anchor: "undo",
    })
    expect(search({ index, query: "save as test" })[0]?.ref).toEqual({
      topic: "tasks",
      anchor: "test",
    })
  })
})

const feed = (messages: ChatMessage[]) => ({
  conversation_id: "c",
  cursor: messages.at(-1)?.id ?? null,
  messages,
})

/** A builder call the replay must not make. */
const notCalled = () => Promise.reject(new Error("the replay sent something"))

describe("replay a chat on a new version", () => {
  it("re-sends the turns, updates and clock jumps, tapping the new buttons by id", async () => {
    const sent: (PreviewTurnSend | PreviewEvent | { advance: string })[] = []
    const asking = message({
      id: "02",
      text: "Is this your account?",
      choices: [
        { label: "Yes", payload: "re1:NEW:confirm_one:yes" },
        { label: "No", payload: "re1:NEW:confirm_one:no" },
      ],
    })
    const api: ReplayApi = {
      sendPreviewTurn: (_id, turn) => {
        sent.push(turn)

        return Promise.resolve({
          ok: true,
          data: {
            ...feed([message({ id: "03", text: "Raised." })]),
            duplicate: false,
            queued: false,
            session: previewSession(),
          },
          etag: null,
        })
      },
      postPreviewEvent: (_id, event) => {
        sent.push(event)

        return Promise.resolve({
          ok: true,
          data: feed([message({ id: "04", text: "Update." })]),
          etag: null,
        })
      },
      advancePreviewClock: ({ advance }) => {
        sent.push({ advance })

        return Promise.resolve({ ok: true, data: { clock_at: "", feed: feed([]) }, etag: null })
      },
      previewMessages: () => Promise.resolve({ ok: true, data: feed([asking]), etag: null }),
    }
    const result = await replayActions({
      api,
      previewId: "p",
      initial: feed([asking]),
      actions: [
        { kind: "taps", button: "yes", label: "Yes" },
        { kind: "event", source: "ticket", status: "RESOLVED" },
        { kind: "clock", advance: "1h" },
      ],
    })

    expect(result.stopped).toBeNull()
    expect(result.done).toBe(3)
    expect(sent).toMatchObject([
      { button: "re1:NEW:confirm_one:yes" },
      { source: "ticket", status: "RESOLVED" },
      { advance: "1h" },
    ])
    expect(result.feed.messages.map((m) => m.id)).toEqual(["02", "03", "04"])
  })

  it("stops at the first difference: a tapped button the new version does not offer", async () => {
    const api: ReplayApi = {
      sendPreviewTurn: notCalled,
      postPreviewEvent: notCalled,
      advancePreviewClock: notCalled,
      previewMessages: notCalled,
    }
    const result = await replayActions({
      api,
      previewId: "p",
      initial: { conversation_id: "c", cursor: null, messages: [] },
      actions: [{ kind: "taps", button: "yes", label: "Yes" }],
    })

    expect(result.done).toBe(0)
    expect(result.stopped).toContain("‘Yes’")
  })
})
