/**
 * What the author did in a test chat, in order: the customer's turns (says and taps),
 * the simulated system updates and the clock jumps. "Replay this chat on the new version"
 * re-sends them to a new preview, and "Save as test" turns them into a scenario.
 *
 * Kept per preview in `localStorage` (a reload, or the chat
 * opened again from "Your open test chats" in another tab, keeps it; it is never shared or read
 * back by the server), so every read and write tolerates storage being unavailable. When it is
 * missing or shorter than the conversation the server holds, `reconcileRecording` rebuilds the
 * customer's turns from the server's messages and says what it could not rebuild.
 */
import type { PreviewCreate, TestChatMode } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { isObject, isOneOf, isString } from "@/shared/lib/guards"
import type { JsonObject } from "@/shared/lib/json"

/** One thing the author did in a test chat: a customer turn, a system update or a clock jump. */
export type RecordedAction =
  | { kind: "says"; text: string }
  /** `button`: the id a scenario taps (`yes`); `label`: what the customer saw ("Yes"). */
  | { kind: "taps"; button: string; label: string }
  | { kind: "event"; source: string; status: string }
  /** A duration the clock moved, as the API takes it (`1h`, `1d`). */
  | { kind: "clock"; advance: string }

/** How a preview's world started: who the customer is and how the chat opened. */
export interface RecordedStart {
  mode?: TestChatMode
  channel: string
  fixture: string | null
  userKey: string | null
  /** The start intent the chat opened with (null: the opening reply). */
  intent: string | null
  /** Original standalone inputs; undefined means unknown or a root/via-caller preview. */
  inputs?: JsonObject
}

/**
 * A recording's start, from the preview's create request; a copy of its inputs, taken before the
 * preview changes its runtime context. A connected chat keeps only its channel.
 */
export function recordedStartOf(request: PreviewCreate): RecordedStart {
  if (request.mode === "connected")
    return {
      mode: "connected",
      channel: request.channel ?? "web",
      fixture: null,
      userKey: null,
      intent: null,
    }

  const opened = {
    channel: request.channel ?? "web",
    fixture: request.fixture ?? null,
    userKey: request.user_key ?? null,
    intent: request.start?.intent ?? null,
  }
  // `mode` stays the first key, so the stored JSON keeps its key order.
  const start: RecordedStart = request.mode ? { mode: request.mode, ...opened } : opened

  if (!request.via && request.inputs != null) start.inputs = structuredClone(request.inputs)

  return start
}

/** A test chat's recording: how its world started and what was done, in order. */
export interface Recording {
  start: RecordedStart
  actions: RecordedAction[]
}

/**
 * The button id inside a choice payload. A question's buttons carry `re1:<traversal>:<node>:<id>`
 * so a tap answers that exact question; a scenario names only the id (`{button: yes}`). Any
 * other payload (a topic menu's intent id) is the id itself.
 */
export function buttonIdOf(payload: string): string {
  const match = /^re\d+:[^:]+:[^:]+:(.+)$/.exec(payload)

  return match ? defined(match[1], "match[1]") : payload
}

/** The choice of a reply that a recorded tap stands for: the same button id, else the same label. */
export function matchChoice<C extends { payload: string; label: string }>(
  choices: readonly C[],
  tap: { button: string; label: string },
): C | null {
  return (
    choices.find((c) => buttonIdOf(c.payload) === tap.button) ??
    choices.find((c) => c.label.trim().toLowerCase() === tap.label.trim().toLowerCase()) ??
    null
  )
}

export function withAction(recording: Recording, action: RecordedAction): Recording {
  return { ...recording, actions: [...recording.actions, action] }
}

const KEY = (previewId: string) => `builder-ui:preview-recording:${previewId}`

/** Drops a preview's stored recording (both storages; blocked storage is ignored). */
export function forgetRecording(previewId: string): void {
  try {
    window.localStorage.removeItem(KEY(previewId))
    window.sessionStorage.removeItem(KEY(previewId))
  } catch {
    // Storage is optional; connected chats are never written here.
  }
}

/** Stores a preview's recording; a connected chat's is forgotten instead. */
export function saveRecording(previewId: string, recording: Recording): void {
  if (recording.start.mode === "connected") return forgetRecording(previewId)

  try {
    window.localStorage.setItem(KEY(previewId), JSON.stringify(recording))
  } catch {
    // Storage unavailable (private window, blocked): the recording lives only in memory.
  }
}

/** A stored recording read back: one to keep, a connected chat's (to forget), or none. */
export type StoredRecording =
  | { kind: "kept"; recording: Recording }
  | { kind: "connected" }
  | { kind: "none" }

const nullableString = (value: unknown): string | null | undefined => {
  if (value === undefined || value === null) return null

  return isString(value) ? value : undefined
}

/** A stored action, or null when it is not one this page records. */
function parseAction(value: unknown): RecordedAction | null {
  if (!isObject(value)) return null

  switch (value.kind) {
    case "says":
      return isString(value.text) ? { kind: "says", text: value.text } : null
    case "taps":
      return isString(value.button) && isString(value.label)
        ? { kind: "taps", button: value.button, label: value.label }
        : null
    case "event":
      return isString(value.source) && isString(value.status)
        ? { kind: "event", source: value.source, status: value.status }
        : null
    case "clock":
      return isString(value.advance) ? { kind: "clock", advance: value.advance } : null
    default:
      return null
  }
}

/** A stored start, or null when a field has the wrong type (a missing nullable one is null). */
function parseStart(value: unknown): RecordedStart | null {
  if (!isObject(value) || !isString(value.channel)) return null

  const fixture = nullableString(value.fixture)
  const userKey = nullableString(value.userKey)
  const intent = nullableString(value.intent)

  if (fixture === undefined || userKey === undefined || intent === undefined) return null

  if (value.mode !== undefined && !isOneOf(TEST_CHAT_MODES, value.mode)) return null

  if (value.inputs !== undefined && !isJsonObject(value.inputs)) return null

  return {
    ...(value.mode === undefined ? {} : { mode: value.mode }),
    channel: value.channel,
    fixture,
    userKey,
    intent,
    ...(value.inputs === undefined ? {} : { inputs: value.inputs }),
  }
}

const TEST_CHAT_MODES = ["preview", "connected"] as const satisfies readonly TestChatMode[]

/** A JSON object: what `JSON.parse` gives for `{…}`, whose values are all JSON. */
function isJsonObject(value: unknown): value is JsonObject {
  return isObject(value)
}

/** A stored value as a recording: a valid `start` and a list of valid actions, else null. */
function parseStoredRecording(value: unknown): Recording | null {
  if (!isObject(value) || !Array.isArray(value.actions)) return null

  const start = parseStart(value.start)
  const actions = value.actions.map(parseAction)

  if (!start || actions.some((action) => action === null)) return null

  return { start, actions: actions.filter((action) => action !== null) }
}

/**
 * The recording stored as `raw`. A connected chat's is never kept, whatever else it holds; any
 * other value needs a well-formed `start` and `actions` list. Text that is not JSON, or a
 * recording with any malformed part, is none (the chat is then rebuilt from the server).
 */
export function parseRecording(raw: string): StoredRecording {
  let parsed: unknown

  try {
    parsed = JSON.parse(raw)
  } catch {
    return { kind: "none" }
  }

  if (isObject(parsed) && isObject(parsed.start) && parsed.start.mode === "connected")
    return { kind: "connected" }

  const recording = parseStoredRecording(parsed)

  return recording ? { kind: "kept", recording } : { kind: "none" }
}

function read(storage: () => Storage, previewId: string): Recording | null {
  try {
    const raw = storage().getItem(KEY(previewId))

    if (!raw) return null

    const stored = parseRecording(raw)

    if (stored.kind === "connected") {
      forgetRecording(previewId)

      return null
    }

    return stored.kind === "kept" ? stored.recording : null
  } catch {
    return null
  }
}

/** A preview's stored recording, or null when there is none to keep. */
export function loadRecording(previewId: string): Recording | null {
  // `sessionStorage`: where older builds kept recordings.
  return read(() => window.localStorage, previewId) ?? read(() => window.sessionStorage, previewId)
}

/** A conversation message as the recording reads it (the preview feed's shape). */
export interface FedMessage {
  direction: "in" | "out"
  text: string | null
  button?: string | null
  message_id?: string | null
  meta?: { source?: string | null } | null
}

/** Whether a message is the customer's own turn (not the words the preview sent to open the chat). */
function isCustomerTurn(m: FedMessage): boolean {
  return m.direction === "in" && !(m.message_id ?? "").startsWith("preview:")
}

/** The customer's says and taps, rebuilt from the server's messages. Pure. */
export function turnsFromFeed(messages: readonly FedMessage[]): RecordedAction[] {
  return messages.flatMap((m): RecordedAction[] => {
    if (!isCustomerTurn(m)) return []

    return [
      m.button
        ? { kind: "taps", button: buttonIdOf(m.button), label: m.text ?? "" }
        : { kind: "says", text: m.text ?? "" },
    ]
  })
}

/** The recording to save or replay, and whether it had to be rebuilt. */
export interface ReconciledRecording {
  recording: Recording
  /** The recording was rebuilt from the server's messages (it was missing or shorter). */
  rebuilt: boolean
  /** System updates or time jumps happened that a rebuilt recording cannot hold. */
  missingSystem: boolean
}

/**
 * The recording to save or replay: this tab's when it holds
 * every customer turn the server has; else the turns rebuilt from the server's messages, with
 * `missingSystem` when the chat shows automatic messages (after an update or a timer) that the
 * rebuilt recording cannot reproduce. Pure.
 */
export function reconcileRecording(
  recorded: Recording,
  messages: readonly FedMessage[],
): ReconciledRecording {
  let turns = 0
  let kept = 0

  for (const a of recorded.actions) {
    if (a.kind === "says" || a.kind === "taps") turns += 1
    else if (a.kind === "event" || a.kind === "clock") kept += 1
  }

  const fed = messages.filter(isCustomerTurn).length

  if (fed <= turns) return { recording: recorded, rebuilt: false, missingSystem: false }

  const firstTurn = messages.findIndex(isCustomerTurn)
  const automatic = messages.some(
    (m, i) => i > firstTurn && m.direction === "out" && m.meta?.source === "system",
  )

  return {
    recording: { start: recorded.start, actions: turnsFromFeed(messages) },
    rebuilt: true,
    missingSystem: kept > 0 || automatic,
  }
}
