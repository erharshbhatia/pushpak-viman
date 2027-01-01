/**
 * "Save as test": a scenario built from a test chat in one click. The
 * author never writes a script; the builder takes:
 *
 * - the customer and channel the chat started with (`fixture`, `contact`);
 * - the start: the customer's opening words the preview sent for its start intent, or its tap on
 *   the menu choice (`user: {button: re1c:intent:…}`), which the runner takes without AI;
 * - every turn in order: what the customer said (`user: text`) and tapped (`user: {button}`),
 *   the system updates (`event`) and the clock jumps (`advance`);
 * - the ending from the final state: the outcome when the conversation finished (`assert`), or
 *   where it waits now (a closing `expect` with its status and node), plus how often each
 *   write operation ran (`assert.tool_calls`), so "raised exactly once" is part of the test.
 *
 * An event's key is the record the chat itself created, so the test follows its own record:
 * the reference a waiting node's explicit key reads (`ctx.ticket.ticket_id` → `$ticket.ticket_id`),
 * else the one the action linking the source saved (its declared reference).
 * Pure: no React, no API.
 */
import { menuIntent, eventKeyRef } from "@/entities/flow"
import type { ScenarioFixture, RecordedAction } from "@/entities/scenario"
import type { ToolOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

/** Where the chat ended, from its newest traversal report. */
export interface ChatEnding {
  /** Traversal status (`COMPLETED`, `WAITING_EVENT`, …), or null when no workflow started. */
  status: string | null
  /** The frame path of the node it is at (`wait_update`, `find_account/confirm_one`). */
  cursor: string | null
  outcome: string | null
  /** Calls per write operation (op class other than READ). */
  writes: Record<string, number>
}

export interface ChatForTest {
  name: string
  /** The scenarios the draft has (the new id must not clash). */
  existing: readonly JsonValue[]
  channel: string
  fixture: ScenarioFixture | null
  userKey: string | null
  /** What the preview sent as the customer to start (its start intent's words), in order. */
  opening: readonly string[]
  actions: readonly RecordedAction[]
  ending: ChatEnding
  /** The draft's spec: event keys come from its waiting nodes and actions. */
  spec: JsonObject
  /** The catalog's tools (their declared status updates name the record an update is about). */
  tools?: readonly ToolOut[]
  /** A generated harness starts the reusable part automatically in a standalone test. */
  standalone?: boolean
  /** Exact original standalone inputs, including an empty object. */
  inputs?: JsonObject
}

export type TestBuild = { ok: true; scenario: JsonObject } | { ok: false; reason: string }

/**
 * A scenario id from a name: lowercase letters, digits and `_`, starting with a letter (`test_`
 * otherwise), made unique among `existing` with `_2`, `_3`, ….
 */
export function scenarioIdFor(name: string, existing: readonly JsonValue[]): string {
  const slug = name
    .normalize("NFKD")
    .replace(/[^A-Za-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toLowerCase()
    .slice(0, 40)
  const base = /^[a-z]/.test(slug) ? slug : `test_${slug || "1"}`.replace(/_+$/, "")
  const taken = new Set(existing.map((s) => asObject(s).id))

  if (!taken.has(base)) return base

  let n = 2

  while (taken.has(`${base}_${n}`)) n++

  return `${base}_${n}`
}

interface EventKeyForInput {
  spec: JsonObject
  source: string
  tools?: readonly ToolOut[]
}

/** `$ticket.ticket_id`: the record an update on `source` is about (`status-updates.ts`), else null. */
export function eventKeyFor({ spec, source, tools = [] }: EventKeyForInput): string | null {
  return eventKeyRef({ spec, tools, source })
}

interface EntryOfInput {
  action: RecordedAction
  spec: JsonObject
  tools: readonly ToolOut[]
}

function entryOf({ action, spec, tools }: EntryOfInput): JsonObject {
  switch (action.kind) {
    case "says":
      return { user: action.text }
    case "taps":
      return { user: { button: action.button } }
    case "event": {
      const key = eventKeyFor({ spec, source: action.source, tools })

      return { event: { source: action.source, ...(key ? { key } : {}), status: action.status } }
    }

    case "clock":
      return { advance: action.advance }
    default:
      return unreachable(action)
  }
}

/**
 * The scenario "Save as test" saves for `chat`, or why it cannot yet: no name, nothing done in
 * the chat, or a reusable part's inputs unknown.
 */
export function scenarioFromChat(chat: ChatForTest): TestBuild {
  const name = chat.name.trim()

  if (!name) return { ok: false, reason: "Give the test a name." }

  if (chat.standalone && chat.inputs === undefined)
    return {
      ok: false,
      reason:
        "The original inputs for this reusable part are unavailable. Restart the test chat with its inputs before saving a test.",
    }

  const script: JsonObject[] = [
    ...chat.opening.flatMap((text): JsonObject[] => {
      if (chat.standalone && menuIntent(text) === "PREVIEW_SUBGRAPH") return []

      if (!text.trim()) return []

      return [menuIntent(text) ? { user: { button: text.trim() } } : { user: text }]
    }),
    ...chat.actions.map((a) => entryOf({ action: a, spec: chat.spec, tools: chat.tools ?? [] })),
  ]
  const { ending } = chat
  const finished = ending.status === "COMPLETED"

  if (
    ending.status &&
    (script.length > 0 || chat.standalone) &&
    (!finished || (chat.standalone && script.length === 0))
  )
    script.push({
      expect: { status: ending.status, ...(ending.cursor ? { cursor: ending.cursor } : {}) },
    })

  if (script.length === 0)
    return {
      ok: false,
      reason: "Nothing to save yet: chat as the customer first (say something or tap a button).",
    }

  const assert: JsonObject = {}

  if (finished && ending.outcome) assert.outcome = ending.outcome

  if (Object.keys(ending.writes).length > 0) assert.tool_calls = { ...ending.writes }

  const scenario: JsonObject = { id: scenarioIdFor(name, chat.existing), title: name }

  if (chat.standalone && chat.inputs !== undefined) scenario.input = structuredClone(chat.inputs)

  if (chat.fixture) scenario.fixture = chat.fixture

  const contact: JsonObject = { channel: chat.channel.toUpperCase() }

  if (chat.fixture && chat.userKey) contact.mobile = chat.userKey

  scenario.contact = contact
  scenario.script = script

  if (Object.keys(assert).length > 0) scenario.assert = assert

  return { ok: true, scenario }
}

/** The frame path of a traversal's position: graph ids of the frames below the root, then the node. */
export function framePath(
  frames: readonly { graph: string; cursor: string }[],
  cursor: string,
): string {
  const below = frames.slice(1).map((f) => {
    const at = f.graph.indexOf("@")

    return at < 0 ? f.graph : f.graph.slice(0, at)
  })
  const node =
    frames.length > 0
      ? defined(frames[frames.length - 1], "frames[frames.length - 1]").cursor
      : cursor

  return [...below, node].join("/")
}

/**
 * Calls per write operation in a traversal's tool calls. Reads are not part of the test, nor
 * the engine's own bookkeeping (`engine.*`, such as remembering a contact), which the author
 * never chose.
 */
export function writeCounts(
  calls: readonly { tool: string; op_class: string }[],
): Record<string, number> {
  const out: Record<string, number> = {}

  for (const call of calls)
    if (call.op_class !== "READ" && !call.tool.startsWith("engine."))
      out[call.tool] = (out[call.tool] ?? 0) + 1

  return out
}
