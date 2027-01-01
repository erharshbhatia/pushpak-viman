import { lookup } from "@/shared/lib/guards"
/**
 * Where customers can use a workflow. `requires.channels` empty
 * means every channel the tenant has (routing/catalog.py `IntentEntry.channels`), which is the
 * default; authors may untick some in a plain checklist with friendly names. Channel names are
 * compared case-insensitively by the router; this UI writes them upper case, as the seeded
 * graphs do. The internal `CLI` channel is never offered. Pure.
 */

/** Friendly names of the channels the conversation layer knows (domain/contact.py). */
const CHANNEL_NAMES = {
  WEB: "Website chat",
  WHATSAPP: "WhatsApp",
  EMAIL: "Email",
  SOCIAL: "Social media",
  VOICE: "Phone call",
} satisfies Record<string, string>

/** Channels for testing, never offered to authors. */
const INTERNAL = new Set(["CLI"])

/** Whether `channel` is a test-only channel (the test console), never shown to authors. */
export function isInternalChannel(channel: string): boolean {
  return INTERNAL.has(channel.toUpperCase())
}

/** The channels an author reads about: test-only ones left out. */
export function authorChannels(channels: readonly string[]): string[] {
  return channels.filter((c) => !isInternalChannel(c))
}

/** Used when the engine does not say which channels it has (no preview world configured). */
const DEFAULT_CHANNELS: readonly string[] = ["WEB", "WHATSAPP"]

/** The tenant's channels (upper case, internal ones dropped), from `/previews/options` when known. */
export function tenantChannels(offered: readonly string[] | undefined): string[] {
  const channels = (offered ?? []).flatMap((c) => {
    const upper = c.toUpperCase()

    return INTERNAL.has(upper) ? [] : [upper]
  })

  return channels.length > 0 ? [...new Set(channels)] : [...DEFAULT_CHANNELS]
}

/** A channel's display name (`WHATSAPP` → "WhatsApp"); an unknown one as given. */
export function channelLabel(channel: string): string {
  return lookup(CHANNEL_NAMES, channel.toUpperCase()) ?? channel
}

interface UnknownChannelsInput {
  declared: readonly string[]
  known: readonly string[]
}

/** Declared channels the tenant does not have (a typo like "Chatbot" never routes). */
export function unknownChannels({ declared, known }: UnknownChannelsInput): string[] {
  const names = new Set([...known, ...INTERNAL].map((c) => c.toUpperCase()))

  return declared.filter((c) => !names.has(c.toUpperCase()))
}

/** Whether `channel` is ticked: every channel is, when none is listed. */
export function isOffered(declared: readonly string[], channel: string): boolean {
  return declared.length === 0 || declared.some((c) => c.toUpperCase() === channel.toUpperCase())
}

interface ToggleChannelInput {
  declared: readonly string[]
  all: readonly string[]
  channel: string
  on: boolean
}

/**
 * The channel list after ticking (`on`) or unticking `channel`. Ticking every channel writes
 * the empty list (every channel, including ones the tenant adds later); unknown names drop out.
 * The last channel cannot be unticked (an empty list would mean every channel again).
 */
export function toggleChannel({ declared, all, channel, on }: ToggleChannelInput): string[] {
  const ticked = all.filter((c) =>
    c.toUpperCase() === channel.toUpperCase() ? on : isOffered(declared, c),
  )

  if (ticked.length === 0) return [...declared]

  return ticked.length === all.length ? [] : ticked
}
