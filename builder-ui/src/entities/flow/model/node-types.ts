/**
 * The node types this engine release knows and the one line that says what each does. The node
 * editors and the help guide both read the summaries here, so they agree, and the guide does not
 * load the editors to get them.
 */

/** The 18 node types of this engine release (graph-format §6.5). */
export const NODE_TYPES = [
  "ACT",
  "AGENT",
  "BRANCH",
  "CHOOSE",
  "COLLECT",
  "COMPLETE",
  "CONFIRM",
  "DECIDE",
  "EXTRACT",
  "FAIL",
  "FETCH",
  "HANDOFF",
  "INFORM",
  "RESPOND",
  "SET",
  "SUBGRAPH",
  "WAIT_EVENT",
  "WAIT_TIMER",
] as const
export type NodeTypeName = (typeof NODE_TYPES)[number]

/** One line on what each node type does (graph-format §6.4). */
export const NODE_SUMMARIES = {
  ACT: "Change something in a system (open a ticket, book a visit), once only, even if the customer asks twice.",
  AGENT:
    "Let the AI look things up to answer a question, a few look-ups at most; it never changes anything.",
  BRANCH:
    "Go different ways depending on what is known (if … otherwise …), or on the value of one detail.",
  CHOOSE: "Offer the customer a list to pick from: fixed answers, or items looked up for them.",
  COLLECT:
    "Ask the customer for a detail, check the answer, and ask again a few times if it is not right.",
  COMPLETE:
    "End the conversation here, with how it ended (a reusable part also says what it gives back).",
  CONFIRM: "Ask a yes/no question with two buttons; a typed yes or no is understood too.",
  DECIDE: "Decide with a rules table: the first rule that fits gives the answer.",
  EXTRACT:
    "Let the AI pick out details (a number, a date, a name) from what the customer wrote or sent.",
  FAIL: "Stop here because something went wrong that should not happen.",
  FETCH:
    "Look up information in a system (an account, an order, a booking) without changing anything.",
  HANDOFF:
    "Hand the conversation to a person in a team, and carry on when they hand it back (or if nobody picks it up in time).",
  INFORM: "Send the customer a message and go on to the next card.",
  RESPOND: "Reply to the customer and go on to the next card.",
  SET: "Remember a value for later cards, worked out from what is already known.",
  SUBGRAPH: "Run a ready-made flow (such as identifying the customer) and go on by how it ended.",
  WAIT_EVENT:
    "Wait for the system to send an update about a request made earlier (or until the time runs out).",
  WAIT_TIMER: "Wait a while before going on.",
} satisfies Record<NodeTypeName, string>
