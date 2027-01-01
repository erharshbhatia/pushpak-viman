/**
 * The words a step's name is made of when the author typed none: a talk step is named from what
 * the bot says ("Ask: Is this the right one?", "Tell: Your ticket is open"); an id or a saved
 * value the builder generated itself
 * (`collect_1`, `respond_9f3a2b1c`, `offer_a_list_to_choose_from`) is never shown as a name;
 * and the kind of step the palette fills in as a placeholder ("Offer a list to choose from") is
 * not the author's name. Pure; engine-generic: no tenant words.
 */
import { lookup } from "@/shared/lib/guards"

import { FRIENDLY } from "./catalog-friendly"
import { slugify } from "./ids"

/** How many words of a message a name keeps, and at most how many characters. */
const NAME_WORDS = 6
const NAME_CHARS = 42

/** What a talk step does, as the first word of its name. */
const TALK_PREFIX = {
  COLLECT: "Ask",
  CONFIRM: "Ask",
  CHOOSE: "Ask",
  INFORM: "Tell",
  RESPOND: "Reply",
} satisfies Record<string, string>

/**
 * Names the builder (or an earlier version of it) gave a step that the author never typed: the
 * palette's kind titles and the generic card names. Kept as text so a title saved by an older
 * build ("Offer a list to choose from") still reads as unnamed.
 */
const PLACEHOLDER_NAMES = new Set(
  [
    "Ask for information",
    "Ask a yes/no question",
    "Offer a list to choose from",
    "Tell the customer (and continue)",
    "Tell the customer",
    "Reply to the customer",
    "Look up data",
    "Do an action in a system",
    "Do an action",
    "Set a value",
    "Decide by rules",
    "Split the path",
    "Decide the path",
    "Wait for an event",
    "Wait for an update",
    "Wait for a time",
    "Wait a while",
    "Hand to a person",
    "Read details with AI",
    "Investigate with AI",
    "AI assistant",
    "Finish (success)",
    "Finish (failure)",
    "Finish",
    "Ends with a problem",
    "Run another graph",
    "Run another flow",
    "Ask yes or no",
    "Ask for a detail",
    "Offer a choice",
  ].map((n) => n.toLowerCase()),
)

/** Every node type the builder knows, lower case (`collect`, `wait_event`, ...). */
function knownTypes(): string[] {
  return [...Object.keys(FRIENDLY), "UNKNOWN"].map((t) => t.toLowerCase())
}

let slugs: Set<string> | null = null

/** Slugs of the placeholder names (`offer_a_list_to_choose_from`), which generated ids are made of. */
function placeholderSlugs(): Set<string> {
  if (slugs) return slugs

  const out = new Set<string>()

  for (const name of PLACEHOLDER_NAMES) {
    const slug = slugify(name)

    if (slug) out.add(slug)
  }

  for (const f of Object.values(FRIENDLY)) {
    const slug = slugify(f.title)

    if (slug) out.add(slug)
  }

  slugs = out

  return out
}

/** Whether `name` is a kind-of-step placeholder rather than a name the author gave. */
export function isPlaceholderName(name: string): boolean {
  const trimmed = name.trim().toLowerCase()

  if (PLACEHOLDER_NAMES.has(trimmed)) return true

  return Object.values(FRIENDLY).some((f) => f.title.toLowerCase() === trimmed)
}

/**
 * Whether `id` (a node id or a saved value's name) was made up by the builder rather than typed
 * by an author: `<type>_<n>`, `<type>_<8 hex>` (a step added from an exit), a placeholder's slug
 * with an optional number (`offer_a_list_to_choose_from_2`), `step`, `node`, `result`. Such an
 * id says nothing about the step, so it is never shown as its name.
 */
export function isGeneratedId(id: string): boolean {
  const bare = id.trim().toLowerCase()

  if (bare === "") return true

  const stem = bare.replace(/_(\d+|[0-9a-f]{8})$/, "")

  if (["step", "node", "result", "new_value", "value"].includes(stem)) return true

  if (knownTypes().includes(stem)) return true

  return placeholderSlugs().has(stem)
}

/** The first `NAME_WORDS` words of `text` (at most `NAME_CHARS` characters), "…" when cut. */
function firstWords(text: string): string {
  const words = text.split(" ").filter(Boolean)
  let out = ""
  let cut = false

  for (const [index, word] of words.entries()) {
    const next = out ? `${out} ${word}` : word

    if (index >= NAME_WORDS || next.length > NAME_CHARS) {
      cut = true
      break
    }

    out = next
  }

  if (!out) return words[0]?.slice(0, NAME_CHARS) ?? ""

  return cut ? `${out.replace(/[,;:.!?-]+$/, "")}…` : out
}

interface TalkNameInput {
  type: string
  message: string | null | undefined
}

/**
 * A talk step's name from what the bot says: "Ask: Is this the right one?" (a question takes the
 * sentence that asks), "Tell: Your ticket is open". Null for other kinds, for no message,
 * or for a message the AI writes (it has no fixed words to name it by).
 */
export function talkName({ type, message }: TalkNameInput): string | null {
  const prefix = lookup(TALK_PREFIX, type)

  if (!prefix || !message) return null

  if (message.startsWith("(written by AI)")) return null

  const plain = message
    .replace(/[‹›“”"]/g, "")
    .replace(/\s+/g, " ")
    .trim()

  if (plain === "" || plain === "…") return null

  const sentences = plain.split(/(?<=[.?!])\s+/).filter(Boolean)
  const chosen =
    (prefix === "Ask" ? sentences.find((s) => s.endsWith("?")) : undefined) ?? sentences[0] ?? plain
  const words = firstWords(chosen)

  return words ? `${prefix}: ${words}` : null
}

interface IsOwnSlotInput {
  slot: string
  nodeId: string
}

/** Whether a saved value named `slot` is the step's own result, named after the step (not by the author). */
export function isOwnSlot({ slot, nodeId }: IsOwnSlotInput): boolean {
  const bare = slot.trim()

  if (bare === "") return false

  if (isGeneratedId(bare)) return true

  const own = slugify(nodeId) || nodeId

  return bare === own || bare.startsWith(`${own}_`)
}

/** What a step's own result is called on its card: "the answer" for a question, else "the result". */
export function ownResultWords(type: string): string {
  return lookup(TALK_PREFIX, type) === "Ask" ? "the answer" : "the result"
}
