import { lookup } from "@/shared/lib/guards"
/**
 * Plain names for the node types: a friendly title, a
 * one-line purpose and the palette group each type sits in. The raw type stays visible next to
 * the title as a badge. One table, read by the palette, the node card and the node editor.
 * Engine-generic: no tenant or workflow words.
 */

/** The palette's groups of node types, in the order the palette shows them. */
export const FRIENDLY_GROUPS = [
  "Talk to the customer",
  "Look up & act",
  "Decide & route",
  "Wait",
  "AI",
  "Finish",
  "Reuse",
] as const
/** One of the palette's groups. */
type FriendlyGroup = (typeof FRIENDLY_GROUPS)[number]

/** A node type in plain words: its title, what it does, and its palette group. */
interface FriendlyType {
  title: string
  purpose: string
  group: FriendlyGroup
}

/** Node type → its plain-words title, purpose and palette group. */
export const FRIENDLY = {
  COLLECT: {
    title: "Ask for information",
    purpose: "Asks the customer for a value (a number, a date, some text) and checks the answer.",
    group: "Talk to the customer",
  },
  CONFIRM: {
    title: "Ask a yes/no question",
    purpose: "Asks a yes/no question with two buttons; a typed yes or no is understood too.",
    group: "Talk to the customer",
  },
  CHOOSE: {
    title: "Offer a list to choose from",
    purpose: "Shows a list of options as buttons and saves the one the customer picks.",
    group: "Talk to the customer",
  },
  INFORM: {
    title: "Tell the customer (and continue)",
    purpose: "Sends an update mid-flow, e.g. 'We are checking that now', and moves straight on.",
    group: "Talk to the customer",
  },
  RESPOND: {
    title: "Reply to the customer",
    purpose:
      "Sends an answer and moves on, e.g. a status reply when the customer writes during a wait, or a closing message.",
    group: "Talk to the customer",
  },
  FETCH: {
    title: "Look up data",
    purpose: "Reads data from a connected system and saves it for later in the flow.",
    group: "Look up & act",
  },
  ACT: {
    title: "Do an action in a system",
    purpose: "Changes something in a connected system, once, and reports whether it was confirmed.",
    group: "Look up & act",
  },
  SET: {
    title: "Set a value",
    purpose:
      "Calculates or remembers values for later in the flow; nothing is sent to the customer.",
    group: "Look up & act",
  },
  DECIDE: {
    title: "Decide by rules",
    purpose: "Applies a rules table: the first rule that matches sets the outputs.",
    group: "Decide & route",
  },
  BRANCH: {
    title: "Split the path",
    purpose:
      "Sends the conversation down one of several paths by conditions or by the value of a field.",
    group: "Decide & route",
  },
  WAIT_EVENT: {
    title: "Wait for an event",
    purpose: "Pauses until a system sends a matching event (or the time runs out).",
    group: "Wait",
  },
  WAIT_TIMER: {
    title: "Wait for a time",
    purpose: "Pauses for a set time, then continues.",
    group: "Wait",
  },
  HANDOFF: {
    title: "Hand to a person",
    purpose: "Passes the conversation to a human agent and continues when they hand it back.",
    group: "Wait",
  },
  EXTRACT: {
    title: "Read details with AI",
    purpose:
      "Uses AI to pull structured details out of the customer's text, with a confidence check.",
    group: "AI",
  },
  AGENT: {
    title: "Investigate with AI",
    purpose:
      "Lets the AI look things up by itself, within limits, and saves what it found with its evidence.",
    group: "AI",
  },
  COMPLETE: {
    title: "Finish (success)",
    purpose:
      "Ends the flow with an outcome; a ready-made flow returns this outcome to the flow that runs it.",
    group: "Finish",
  },
  FAIL: {
    title: "Finish (failure)",
    purpose: "Ends the flow as failed, with a reason for the logs.",
    group: "Finish",
  },
  SUBGRAPH: {
    title: "Run another graph",
    purpose: "Runs a ready-made flow and continues on the outcome it returns.",
    group: "Reuse",
  },
} satisfies Record<string, FriendlyType>

/** The friendly entry for `type`; an unknown type keeps its raw name. */
export function friendlyOf(type: string): FriendlyType {
  return lookup(FRIENDLY, type) ?? { title: type, purpose: "", group: "Reuse" }
}

const PALETTE_SEPARATOR = " · "

/** A palette item's description: the raw type, then the purpose ("ACT · Changes something …"). */
export function paletteDescription(type: string): string {
  return `${type}${PALETTE_SEPARATOR}${friendlyOf(type).purpose}`
}

/** Order of the groups in the palette; unknown groups go last. */
export function groupRank(group: string): number {
  const i = FRIENDLY_GROUPS.findIndex((g) => g === group)

  return i < 0 ? FRIENDLY_GROUPS.length : i
}
