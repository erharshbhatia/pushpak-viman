import { toolsUsed, specNodes } from "@/entities/flow"
import type {
  PreviewCreate,
  PreviewOptions,
  PreviewSession,
  TestChatMode,
} from "@/shared/api/builder/dto"
import type { JsonObject } from "@/shared/lib/json"

/** The note every connected backend test shows. */
export const CONNECTED_NOTICE =
  "Connected backend test — real backend calls. OTP requests can send a real code after you give permission in the workflow. Nothing is published or activated."

/** Whether a session or request is a connected backend test. */
export function isConnected(value: { mode?: TestChatMode } | null | undefined): boolean {
  return value?.mode === "connected"
}

interface TestChatModeInput {
  options: PreviewOptions
  spec: JsonObject
  viaCaller?: boolean
}

/** Only use the backend when every dependency is advertised as supported. */
export function testChatMode({
  options,
  spec,
  viaCaller = false,
}: TestChatModeInput): TestChatMode {
  if (!options.connected_configured || !options.connected_tools || viaCaller) return "preview"

  if (specNodes(spec).some((node) => node.type === "SUBGRAPH")) return "preview"

  const tools = toolsUsed(spec)

  if (!tools.some((tool) => !tool.startsWith("engine."))) return "preview"

  const supported = new Set(options.connected_tools)

  return tools.every((tool) => supported.has(tool)) ? "connected" : "preview"
}

interface RequestForModeInput {
  request: PreviewCreate
  mode: TestChatMode
  channelKey: string
  options: PreviewOptions
}

/** Connected tests never inherit a mock customer, fixture, or unsupported channel. */
export function requestForMode({
  request,
  mode,
  channelKey,
  options,
}: RequestForModeInput): { ok: true; request: PreviewCreate } | { ok: false; reason: string } {
  if (mode === "preview")
    return options.configured
      ? { ok: true, request: { ...request, mode: "preview" } }
      : { ok: false, reason: "Mock previews are not enabled on this server." }

  if (!options.connected_configured)
    return { ok: false, reason: "Connected backend tests are not enabled on this server." }

  if (!(options.connected_channels ?? []).includes(request.channel ?? "web"))
    return { ok: false, reason: "Choose a channel supported by connected backend tests." }

  if (!channelKey.trim())
    return { ok: false, reason: "The test customer identifier is missing. Start a new test chat." }

  const { fixture: _fixture, user_key: _userKey, ...base } = request

  return { ok: true, request: { ...base, mode: "connected", user_key: channelKey.trim() } }
}

/** A restart is manual; connected recordings must never be replayed or saved as fixtures. */
export function canReplaySession(session: PreviewSession | null | undefined): boolean {
  return session != null && !isConnected(session)
}

/** Whether a chat in `mode` may start without the setup form. */
export function canAutostartMode(mode: TestChatMode, options: PreviewOptions): boolean {
  // Show the setup notice before any chat starts when the server offers connected tests.
  return mode === "preview" && !options.connected_configured
}
