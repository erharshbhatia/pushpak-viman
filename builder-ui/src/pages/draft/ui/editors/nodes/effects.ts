/** Editors for the effect and AI node types: ACT, AGENT, EXTRACT (graph-format §6.4). */
import { NODE_SUMMARIES } from "@/entities/flow"

import { SAVE_AS } from "../../../model/editors/nodes/fields"
import {
  ACTION_CONFIRM,
  ACTION_CORRELATE,
  ACTION_INPUT,
  ACTION_KEY,
  ACTION_TOOL,
  ActionEditor,
} from "./action"
import { defineEditor } from "./define"

export const actEditor = defineEditor(
  {
    type: "ACT",
    summary: NODE_SUMMARIES.ACT,
    fields: [
      ACTION_TOOL,
      ACTION_INPUT,
      ACTION_KEY,
      ACTION_CONFIRM,
      // Status updates are linked by the system; the hand-made link is the panel's
      // own "Advanced" (`ActionEditor`), so it is never shown under "More options".
      { ...ACTION_CORRELATE, advanced: true, visible: () => false },
      SAVE_AS,
      {
        kind: "ctxPath",
        path: ["save_reply_message_as"],
        label: "Save the system’s own words as",
        help: "When the action fails or stays unknown and the connector gives a reply text, it is kept here.",
        advanced: true,
      },
    ],
  },
  ActionEditor,
)

/** The AGENT editor definition: a goal, what it starts from, the tools it may read with, its limits. */
export const agentEditor = defineEditor({
  type: "AGENT",
  summary: NODE_SUMMARIES.AGENT,
  fields: [
    { kind: "ref", source: "prompt", path: ["goal"], label: "Goal (prompt)" },
    {
      kind: "celMap",
      path: ["input"],
      label: "What it knows at the start",
      keyLabel: "input",
      plainNames: true,
      help: "The AI sees these values and nothing else you saved. They are sent to the model as they are, so pass only what the goal needs.",
    },
    {
      kind: "toolList",
      access: "READ",
      path: ["tools"],
      label: "Tools (READ only)",
      help: "Values you fix for a tool are never shown to the AI and it cannot change them; it fills in the others.",
    },
    {
      kind: "budget",
      presets: { small: 3, medium: 6, large: 10 },
      unit: "rounds",
      path: ["max_iterations"],
      label: "Max iterations",
      help: "How many look-ups the model may make before it must answer.",
    },
    {
      kind: "budget",
      presets: { small: 4000, medium: 16000, large: 50000 },
      unit: "tokens",
      path: ["token_budget"],
      label: "Token budget",
      help: "How much the model may read and write in total (about 4 characters per token).",
    },
    {
      kind: "duration",
      path: ["timeout"],
      label: "Stop after…",
      help: "A longer run ends without a result and takes the step’s “If it fails” way out. Empty: the engine’s own limit.",
    },
    { kind: "fieldSpecMap", path: ["output"], label: "Output fields", keyLabel: "field" },
    SAVE_AS,
  ],
})

export const extractEditor = defineEditor({
  type: "EXTRACT",
  summary: NODE_SUMMARIES.EXTRACT,
  fields: [
    {
      kind: "value",
      modes: ["field", "formula"],
      path: ["from"],
      label: "From",
      help: "The text or attachment to read, e.g. turn.text or turn.attachments[0].",
    },
    { kind: "ref", source: "prompt", path: ["prompt"], label: "Prompt" },
    { kind: "typeRef", localOnly: true, path: ["schema"], label: "Schema (local type)" },
    { kind: "confidence", path: ["min_confidence"], label: "Min confidence" },
    SAVE_AS,
  ],
})
