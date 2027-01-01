import { lookup } from "@/shared/lib/guards"
/**
 * Plain words for engine names: a code such as `ECC_ERRORS_FOUND`, a slot such as
 * `ticket_id`, or a path such as `ctx.account.account_id` read as a person would say them ("ECC
 * errors found", "Ticket ID", "Account › Account ID"), and names typed by an author turned into the
 * ids the engine needs (`"Issue type"` → `issue_type`). Generic: no tenant words. Pure.
 */

/**
 * Short words that stay lower case; any other token of three letters or fewer is an abbreviation.
 * Includes the little words of a typed step name ("Check if ticket can be opened" never reads
 * "Check IF ticket can BE opened").
 */
const SMALL_WORDS = new Set([
  "a",
  "add",
  "all",
  "an",
  "and",
  "any",
  "are",
  "as",
  "ask",
  "at",
  "bad",
  "be",
  "big",
  "buy",
  "by",
  "can",
  "day",
  "did",
  "do",
  "due",
  "end",
  "fee",
  "for",
  "get",
  "go",
  "got",
  "had",
  "has",
  "he",
  "her",
  "his",
  "hot",
  "how",
  "if",
  "in",
  "is",
  "it",
  "its",
  "job",
  "let",
  "low",
  "may",
  "me",
  "my",
  "new",
  "no",
  "not",
  "now",
  "of",
  "max",
  "min",
  "off",
  "old",
  "on",
  "one",
  "or",
  "our",
  "out",
  "own",
  "pay",
  "per",
  "put",
  "raw",
  "red",
  "run",
  "see",
  "set",
  "six",
  "so",
  "tax",
  "ten",
  "the",
  "to",
  "too",
  "top",
  "try",
  "two",
  "up",
  "us",
  "use",
  "via",
  "was",
  "way",
  "we",
  "who",
  "why",
  "yes",
  "yet",
  "you",
])

function word(token: string, first: boolean): string {
  const lower = token.toLowerCase()
  const abbreviation = token.length <= 3 && /^[A-Za-z]+$/.test(token) && !SMALL_WORDS.has(lower)

  if (abbreviation) return token.toUpperCase()

  return first ? lower.charAt(0).toUpperCase() + lower.slice(1) : lower
}

/** `ECC_ERRORS_FOUND` → "ECC errors found"; `ticket_id` → "Ticket ID"; `tatHours` → "TAT hours". */
export function humanise(name: string): string {
  const tokens = name
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .split(/[^A-Za-z0-9]+/)
    .filter(Boolean)

  return tokens.map((t, i) => word(t, i === 0)).join(" ")
}

/** `ctx.account.account_id` → "Account › Account ID"; `conversation.contact.mobile` → "Conversation › Contact › Mobile". */
export function plainPath(path: string): string {
  const parts = path.split(".").filter(Boolean)
  const shown = parts[0] === "ctx" ? parts.slice(1) : parts

  return shown.map((p) => humanise(p)).join(" › ") || path
}

const PLAIN_TYPES = {
  string: "Text",
  int: "Whole number",
  decimal: "Number",
  float: "Number",
  number: "Number",
  bool: "Yes/No",
  boolean: "Yes/No",
  timestamp: "Date and time",
  datetime: "Date and time",
  date: "Date",
  duration: "Length of time",
} satisfies Record<string, string>

/** An engine type as an author reads it: `string` → "Text", `list<Account>` → "List of account". */
export function plainType(type: string): string {
  const t = type.trim()
  const known = lookup(PLAIN_TYPES, t.toLowerCase())

  if (known) return known

  const list = /^list\s*[[<]\s*([^\]>]+?)\s*[\]>]$/i.exec(t)

  if (list?.[1]) return `List of ${plainType(list[1]).toLowerCase()}`

  return humanise(t.replace(/^local\./, ""))
}

interface SlugOfInput {
  name: string
  fallback?: string
}

/** A name an author typed as an id: lower case, words joined by `_`, starting with a letter. */
export function slugOf({ name, fallback = "value" }: SlugOfInput): string {
  const slug = name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")

  if (slug === "") return fallback

  return /^[a-z]/.test(slug) ? slug : `${fallback}_${slug}`
}

/** `base`, else `base_2`, `base_3`… — the first not in `taken`. */
export function uniqueId(base: string, taken: Iterable<string>): string {
  const used = new Set(taken)

  if (!used.has(base)) return base

  for (let n = 2; ; n++) if (!used.has(`${base}_${n}`)) return `${base}_${n}`
}
