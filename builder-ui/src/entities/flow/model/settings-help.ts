/**
 * What each graph-level section is for (graph-format §2-§9), shown at the top of its panel.
 * Field-level help comes from the graph schema (`pages/draft/model/settings/schema-help.ts`); these
 * are the section summaries the schema does not carry. Engine-generic: no tenant or workflow words.
 */
import type { SectionKey } from "./sections"

/** Each section's one-line help, shown at the top of its panel. */
export const SECTION_HELP = {
  graph: "The name and description of this workflow, and who looks after it.",
  intents: "What customers say or tap to start this workflow.",
  params: "Shared numbers and settings every card can use, such as a limit or how long to wait.",
  context:
    "The details this workflow remembers during a conversation: what kind each is, where it comes from, how long it stays up to date, and whether it is personal data.",
  types: "Kinds of record this workflow defines for itself (for developers).",
  responses:
    "What the workflow says. Fixed wording is written per language (and, if needed, per channel); AI-worded messages are written by the AI from instructions and the facts you allow, with fixed wording to fall back on.",
  policies:
    "Rules tables for “Decide with rules” cards: rules are tried top to bottom, and the first that fits gives the answer; a fallback row covers missing information.",
  prompts: "Instructions for the AI cards (look things up with AI, pick out details with AI).",
  defaults:
    "Workflows customers start: how long a question waits for the customer’s answer, and which card closes it politely when they stop replying.",
  interface:
    "Reusable parts: what the workflows that use it pass in, what it gives back, and the ways it can end. Worked out from its cards.",
  requires:
    "Where customers can use this workflow, and how sure we must be of who they are before it starts.",
} satisfies Record<SectionKey, string>

/** `freshness` classes (graph-format §4); a duration literal is also accepted. */
export const FRESHNESS_CLASSES = ["REALTIME", "NEAR", "SLOW", "STATIC"] as const

/** The primitive types a type expression can name (graph-format §3). */
export const PRIMITIVE_TYPES = [
  "string",
  "int",
  "bool",
  "decimal",
  "date",
  "datetime",
  "duration",
] as const
