/**
 * A test in one line: who the customer is, what they say and tap, how
 * many system updates and time jumps, and how it should end — "A. Sen · says ‘my power is off’
 * · taps Yes · 2 updates · time passes · should end: Ticket opened". The Tests tab shows it
 * closed; "Edit" opens the form. No ids, keys or codes. Pure.
 */
import { menuIntent, menuLabel, menuStartWords, humanize, outcomeLabel } from "@/entities/flow"
import { fixtureBase, entryKind, scriptOf, typedText } from "@/entities/scenario"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** What a test summary names things with: customers, answers and the workflow. */
export interface SummaryWorld {
  /** Customers of the test data, to name the scenario's (`fixture` + `contact.mobile`). */
  customers: readonly { fixture: string; user_key: string; label: string }[]
  /** A tapped answer's label by its value, when known. */
  answerLabel?: (value: string) => string | null
  /** The workflow's document: a menu start reads with its menu label. */
  spec?: JsonObject | null
}

function quote(text: string, max = 40): string {
  const t = text.trim()

  return `‘${t.length > max ? `${t.slice(0, max - 1)}…` : t}’`
}

/** A test in one line, as the closed test shows it. */
export function scenarioSummary(scenario: JsonValue, world: SummaryWorld): string {
  const s = asObject(scenario)
  const parts: string[] = []
  const fixture = fixtureBase(s.fixture) ?? ""
  const mobile = asObject(s.contact).mobile
  const customer = world.customers.find(
    (c) => c.fixture === fixture && (mobile === undefined || c.user_key === mobile),
  )

  if (customer) parts.push(customer.label)

  let updates = 0
  let clocks = 0

  for (const entry of scriptOf(scenario)) {
    const kind = entryKind(entry)
    const value = asObject(entry)[kind ?? ""]

    if (kind === "user") {
      const said = typedText(value)

      if (said !== null) {
        // The menu's code typed as words (saved before taps were recorded): it cannot start the test.
        const intent = menuIntent(said)

        parts.push(
          intent
            ? `types the menu code for ‘${menuLabel(intent, world.spec)}’`
            : `says ${quote(said)}`,
        )
      } else {
        const button = asObject(value).button
        const start = typeof button === "string" ? menuStartWords(button, world.spec) : null

        if (start) parts.push(start.charAt(0).toLowerCase() + start.slice(1))
        else if (typeof button === "string")
          parts.push(
            `taps ${world.answerLabel?.(button) ?? humanize(button.replace(/^choice\./, ""))}`,
          )
      }
    } else if (kind === "event") updates++
    else if (kind === "advance") clocks++
  }

  if (updates > 0) parts.push(`${updates} ${updates === 1 ? "update" : "updates"}`)

  if (clocks > 0) parts.push("time passes")

  const outcome = asObject(s.assert).outcome

  if (typeof outcome === "string") parts.push(`should end: ${outcomeLabel(outcome)}`)

  return parts.join(" · ")
}
