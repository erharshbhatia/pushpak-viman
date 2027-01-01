/**
 * The name a step made from "＋ new step here…" gets: taken from the way out it was made for
 * ("If Yes" → "After Yes"), never from its kind, and never one a step already has ("… 2").
 */

/** "After <context>", the leading "If"/"When" and quote marks dropped; "New step" without one. */
export function newStepName(context: string | undefined, taken: Iterable<string>): string {
  const core = (context ?? "")
    .replace(/[“”"]/g, "")
    .replace(/^\s*(if|when)\s+/i, "")
    .replace(/\s+/g, " ")
    .trim()
  const base = core ? `After ${core}` : "New step"
  const used = new Set([...taken].map((t) => t.trim().toLowerCase()))

  if (!used.has(base.toLowerCase())) return base

  for (let n = 2; ; n++) if (!used.has(`${base} ${n}`.toLowerCase())) return `${base} ${n}`
}

/** The kinds most graphs use (counted over graphs/), each a one-action entry in a target list. */
export const QUICK_KINDS = ["RESPOND", "CONFIRM", "FETCH", "ACT", "HANDOFF", "COMPLETE"] as const
