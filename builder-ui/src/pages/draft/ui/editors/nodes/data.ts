/**
 * Editors for the data and logic node types: FETCH, SET, DECIDE, BRANCH (graph-format §6.4),
 * in plain words: a lookup by what it looks up and using what; SET as "remember";
 * DECIDE's rules inside the node; BRANCH's own routing editor.
 */
import { NODE_SUMMARIES } from "@/entities/flow"

import { SAVE_AS } from "../../../model/editors/nodes/fields"
import { RulesEditor } from "../decide/RulesEditor"
import { BranchRouting } from "../edges/BranchRouting"
import { defineEditor } from "./define"
import { LOOKUP_INPUT, LOOKUP_OPTIONAL, LOOKUP_SAVE_AS, LOOKUP_TOOL, LookupEditor } from "./lookup"

export const fetchEditor = defineEditor(
  {
    type: "FETCH",
    summary: NODE_SUMMARIES.FETCH,
    fields: [
      {
        kind: "objectMap",
        path: ["calls"],
        label: "What to look up",
        keyLabel: "lookup",
        newValue: { tool: "", input: {} },
        fields: [LOOKUP_TOOL, LOOKUP_INPUT, LOOKUP_SAVE_AS, LOOKUP_OPTIONAL],
      },
      {
        kind: "duration",
        literalOnly: true,
        path: ["deadline"],
        label: "Give up on all the lookups after…",
        help: "They all start at once.",
        advanced: true,
      },
    ],
  },
  LookupEditor,
)

/** The SET editor definition: values to save. */
export const setEditor = defineEditor({
  type: "SET",
  summary: NODE_SUMMARIES.SET,
  fields: [
    {
      kind: "celMap",
      path: ["set"],
      label: "Remember",
      keyLabel: "value",
      keys: { from: "ctxSlots" },
      help: "Name what to remember (a new name creates it), then give its value: text needs no quotes.",
    },
  ],
})

export const decideEditor = defineEditor(
  {
    type: "DECIDE",
    summary: NODE_SUMMARIES.DECIDE,
    fields: [
      {
        kind: "ref",
        source: "policy",
        path: ["policy"],
        label: "Rules table (advanced)",
        advanced: true,
      },
      SAVE_AS,
    ],
  },
  RulesEditor,
)

/**
 * BRANCH: its routing editor edits `switch` and the edges together ("route by
 * conditions" or "by the value of a field"); `fields` declares what it edits.
 */
export const branchEditor = defineEditor({
  type: "BRANCH",
  summary: NODE_SUMMARIES.BRANCH,
  fields: [
    {
      kind: "cel",
      path: ["switch"],
      label: "Route by the value of",
      help: "Empty: route by conditions on next. Set: route by its value (the edges are the values, plus default).",
    },
  ],
  routing: BranchRouting,
})
