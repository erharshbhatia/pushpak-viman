/** What a HANDOFF starts from: the agent's note written from the conversation, and known teams. */
import { textOf, humanise, specNodes, specContext } from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

const SCALAR = /^(string|int|decimal|bool|date|datetime|enum\[.*\])$/

/**
 * The agent's note from the conversation: one line per simple value the flow keeps, each shown
 * only when it is known (a missing value never breaks the message).
 */
export function agentNote(spec: JsonObject): string {
  const lines = Object.entries(specContext(spec)).flatMap(([slot, raw]) =>
    SCALAR.test(textOf(asObject(raw).type).replace(/\s+/g, ""))
      ? [`{% if ctx.${slot} is defined %}${humanise(slot)}: {{ ctx.${slot} }}\n{% endif %}`]
      : [],
  )

  // Each line ends itself, so a detail not known leaves no blank line (one chip per line).
  return lines.length > 0
    ? `The customer needs help from a person.\n\n${lines.join("")}`.trim()
    : "The customer needs help from a person."
}

/** Teams the HANDOFF steps of this graph hand over to, sorted. */
export function knownTeams(spec: JsonObject): string[] {
  const out = new Set<string>()

  for (const { type, stored } of specNodes(spec)) {
    if (type === "HANDOFF" && typeof stored.queue === "string" && stored.queue !== "")
      out.add(stored.queue)
  }

  return [...out].toSorted()
}
