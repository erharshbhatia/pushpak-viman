/**
 * The Connections page: what a connection is, what the page shows, the
 * reachability check, and how connections are configured today (on the server).
 */
import { entry, list, note, p, table, type HelpTopic } from "../types"

export const CONNECTIONS_TOPIC: HelpTopic = {
  id: "connections",
  group: "Reference",
  title: "Connections",
  summary:
    "The systems your workflows can use: what each one can look up and change, which workflows use it, and whether it answers.",
  entries: [
    entry({
      anchor: "what",
      title: "What a connection is",
      blocks: [
        p(
          "A connection links the bot to one outside system. It offers actions: some only **look up** information, others **change** something in the system. When you pick one of its actions on a card, the builder adds the system to the workflow for you; you never list systems by hand.",
        ),
        p(
          "The bot also has built-in actions (counting, remembering who a customer is) that every workflow may use.",
        ),
      ],
      extra: {
        keywords: [
          "connector",
          "system",
          "integration",
          "tool",
          "operation",
          "graph.connectors",
          "FETCH",
          "ACT",
        ],
      },
    }),
    entry({
      anchor: "card",
      title: "What a card shows",
      blocks: [
        table(
          ["Part", "Meaning"],
          [
            [
              "Badge",
              'Which copy of the system it talks to: a test copy, a testing system or the real system; "built in" for the built-in actions.',
            ],
            ["Address", "The host it calls, never a path or a user name."],
            [
              "Sign-in details",
              "Whether they are set (✓ or ✗). Their value never leaves the server and is never shown.",
            ],
            [
              "Looks up / Changes",
              "Its actions by name. Open one for what it needs, what it gives back and why it can refuse. A change is sent once and checked if the answer is unclear.",
            ],
            [
              "Used by",
              "Every workflow that uses it, by name, with the cards that call it. Each link opens that card.",
            ],
            [
              "For developers",
              "Ids, code, the kinds of record it adds, readiness per environment and timeouts.",
            ],
          ],
        ),
      ],
    }),
    entry({
      anchor: "probe",
      title: "Check it answers",
      blocks: [
        p(
          "The button runs the system’s own harmless check once: it asks whether the system answers, and how fast. It never runs an action, so nothing changes anywhere.",
        ),
        list(
          "**Reachable**: the system answered, with the time it took.",
          "**Unreachable**: it did not, with the reason (no answer in time, could not connect, or the sign-in details were refused).",
          "**Not supported**: the system has no such check, so nothing is called. The built-in actions have none.",
        ),
      ],
      extra: { keywords: ["probe", "ping", "health", "status", "reachable", "latency"] },
    }),
    entry({
      anchor: "configure",
      title: "Where connections are set up",
      blocks: [
        p(
          "Your administrator sets up connections on the server; they are read when it starts. Changing them from the builder comes later.",
        ),
        note(
          "For developers: `RE_TOOLS__CONNECTORS` names the connections the actions run on, `RE_TOOLS__EXTENSION_HOOKS` the hooks that add their records and actions to validation, and each connection reads its own settings (address, sign-in details, environment).",
        ),
      ],
      extra: { keywords: ["env", "settings", "configuration", "restart"] },
    }),
  ],
}
