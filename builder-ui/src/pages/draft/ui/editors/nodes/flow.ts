/**
 * Editors for the async, hierarchy and sink node types: WAIT_EVENT, WAIT_TIMER, HANDOFF,
 * SUBGRAPH, COMPLETE, FAIL (graph-format §6.4), in plain words: what the step waits
 * for, the team a person picks it up in, the ready-made flow it uses, how the flow ends.
 */
import { stringsOf, NODE_SUMMARIES } from "@/entities/flow"

import { SAVE_AS } from "../../../model/editors/nodes/fields"
import { defineEditor } from "./define"
import {
  HANDOFF_CUSTOMER,
  HANDOFF_NOTE,
  HANDOFF_QUEUE,
  HANDOFF_REASONS,
  HANDOFF_SLA,
  HANDOFF_TRANSFER,
  HandoffEditor,
} from "./handoff"
import { FLOW_GRAPH, FLOW_INPUT, FLOW_SAVE_AS, SubflowEditor } from "./subflow"
import { WAIT_HINTS, WaitEditor } from "./wait"

export const waitEventEditor = defineEditor(
  {
    type: "WAIT_EVENT",
    summary: NODE_SUMMARIES.WAIT_EVENT,
    fields: [
      { kind: "eventSource", role: "wait", path: ["source"], label: "Waiting for" },
      // No key: an older document's `key` is kept as it is, never shown.
      { kind: "cel", path: ["key"], label: "Which request", advanced: true, visible: () => false },
      WAIT_HINTS,
      SAVE_AS,
    ],
    requiredCommon: ["timeout"],
    edgeLabels: (config) => stringsOf(config.hints).map((h) => `hint.${h}`),
  },
  WaitEditor,
)

/** The WAIT_TIMER editor definition: how long to wait. */
export const waitTimerEditor = defineEditor({
  type: "WAIT_TIMER",
  summary: NODE_SUMMARIES.WAIT_TIMER,
  fields: [{ kind: "duration", path: ["duration"], label: "Wait for" }],
})

export const handoffEditor = defineEditor(
  {
    type: "HANDOFF",
    summary: NODE_SUMMARIES.HANDOFF,
    fields: [
      HANDOFF_QUEUE,
      HANDOFF_REASONS,
      HANDOFF_NOTE,
      HANDOFF_CUSTOMER,
      HANDOFF_SLA,
      HANDOFF_TRANSFER,
    ],
  },
  HandoffEditor,
)

export const subgraphEditor = defineEditor(
  {
    type: "SUBGRAPH",
    summary: NODE_SUMMARIES.SUBGRAPH,
    fields: [FLOW_GRAPH, FLOW_INPUT, FLOW_SAVE_AS],
  },
  SubflowEditor,
)

/** The COMPLETE editor definition: how the conversation ends. */
export const completeEditor = defineEditor({
  type: "COMPLETE",
  summary: NODE_SUMMARIES.COMPLETE,
  fields: [
    { kind: "outcome", path: ["outcome"], label: "How it ends" },
    {
      kind: "text",
      path: ["chat_status"],
      label: "Chat status for the other system",
      help: "Passed on when the conversation ends; the engine does not read it. Not for reusable parts.",
      advanced: true,
    },
    {
      kind: "celMap",
      path: ["output"],
      label: "Gives back",
      keyLabel: "output",
      keys: { from: "interfaceOutputs" },
    },
  ],
})

/** The FAIL editor definition: why the conversation fails. */
export const failEditor = defineEditor({
  type: "FAIL",
  summary: NODE_SUMMARIES.FAIL,
  fields: [
    {
      kind: "value",
      expectedType: "string",
      modes: ["text", "field", "formula"],
      path: ["reason"],
      label: "What went wrong",
      help: "Why this should not have happened, e.g. unexpected state.",
    },
  ],
})
