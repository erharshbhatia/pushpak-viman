/**
 * The channels a test chat starts on, as the setup offers them: the developer console only when
 * nothing else is offered, each by its friendly name. Pure.
 */
import { humanize } from "@/entities/flow"
import { lookup } from "@/shared/lib/guards"

/** Channels an author tests on: the developer console (`cli`) only when nothing else is offered. */
export function authorChannels(channels: readonly string[]): string[] {
  const shown = channels.filter((c) => c.toLowerCase() !== "cli")

  return shown.length > 0 ? shown : [...channels]
}

/** The channels the setup names itself; any other is shown in words. */
type NamedChannel = "web" | "whatsapp" | "cli"

const CHANNEL_LABELS = {
  web: "Website chat",
  whatsapp: "WhatsApp",
  cli: "Console",
} satisfies Record<NamedChannel, string>

/** A channel as the setup's picker names it ("Website chat"), else the name in words. */
export function channelLabel(channel: string): string {
  return lookup(CHANNEL_LABELS, channel.toLowerCase()) ?? humanize(channel)
}
