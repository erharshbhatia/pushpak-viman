/**
 * Ids generated from the names authors type: the
 * author gives a name ("Report a slow job"); the graph id, node id, intent id and menu button id
 * are derived from it, made unique, and never asked for. Pure.
 *
 * A machine id is `^[a-z][a-z0-9_]*$` (graph-format §2.1; node ids alike). A name with no Latin
 * letters or digits (say, Hindi only) has no slug; callers fall back to a generic base.
 */

/** Longest generated id; longer slugs are cut at a word boundary. */
const MAX_ID_LENGTH = 40

const MACHINE_ID = /^[a-z][a-z0-9_]*$/

/** Whether `text` is already a machine id (lowercase letters, digits and `_`, starting with a letter). */
export function isMachineId(text: string): boolean {
  return MACHINE_ID.test(text)
}

/**
 * `"Report slow job / memory issue!"` → `report_slow_job_memory_issue`; `""` when the
 * name has no Latin letters or digits. Accents are dropped (`café` → `cafe`); an id never
 * starts with a digit (`"24h desk"` → `n_24h_desk`).
 */
export function slugify(name: string, maxLength = MAX_ID_LENGTH): string {
  const words = name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean)

  if (words.length === 0) return ""

  let slug = ""

  for (const word of words) {
    const next = slug ? `${slug}_${word}` : word

    if (next.length > maxLength) {
      if (!slug) slug = word.slice(0, maxLength)

      break
    }

    slug = next
  }

  return /^[a-z]/.test(slug) ? slug : `n_${slug}`.slice(0, maxLength)
}

/** `base`, else `base_2`, `base_3`, ... — the first not in `taken`. */
export function uniqueId(base: string, taken: Iterable<string>): string {
  const used: ReadonlySet<string> = taken instanceof Set ? taken : new Set(taken)

  if (!used.has(base)) return base

  for (let n = 2; ; n++) {
    const candidate = `${base}_${n}`

    if (!used.has(candidate)) return candidate
  }
}

/** A graph id for a new workflow named `name`: its slug (or `workflow`), unique among `taken`. */
export function graphIdFromName(name: string, taken: Iterable<string>): string {
  return uniqueId(slugify(name) || "workflow", taken)
}

interface NodeIdFromNameInput {
  name: string
  taken: Iterable<string>
  fallback: string
}

/** A node id from its name, unique among `taken`; `fallback` (e.g. `collect`) when the name has no slug. */
export function nodeIdFromName({ name, taken, fallback }: NodeIdFromNameInput): string {
  return uniqueId(slugify(name) || fallback, taken)
}

/** An intent id from what the customer wants: `REPORT_SLOW_JOB`, unique among `taken`. */
export function intentIdFromName(name: string, taken: Iterable<string>): string {
  const base = (slugify(name) || "request").toUpperCase()

  return uniqueId(base, taken)
}

interface NewWorkflowIntentIdInput {
  name: string
  graphId: string
  taken: Iterable<string>
}

/**
 * The intent id of a new workflow's first way to start: from the name,
 * but when the workflow's id had to be suffixed because the name is taken (`report_slow_job_2`)
 * from that id, so two workflows with the same name never claim the same intent; and unique
 * among `taken` (the intents other workflows use).
 */
export function newWorkflowIntentId({ name, graphId, taken }: NewWorkflowIntentIdInput): string {
  const slug = slugify(name)
  const base = slug && graphId !== slug && graphId.startsWith(`${slug}_`) ? graphId : name

  return intentIdFromName(base, taken)
}

/** Prefix of the menu button ids this UI generates (the seeded graphs use `menu.<graph>`). */
const MENU_BUTTON_PREFIX = "menu."

/** The menu button id for a label: `"Report a slow job"` → `menu.report_slow_job`; `''` when no slug. */
export function buttonIdFromLabel(label: string): string {
  const slug = slugify(label)

  return slug ? `${MENU_BUTTON_PREFIX}${slug}` : ""
}

/** The label a button id reads as: `menu.report_slow_job` → `Report a slow job`. */
export function labelOfButton(buttonId: string): string {
  const bare = buttonId.startsWith(MENU_BUTTON_PREFIX)
    ? buttonId.slice(MENU_BUTTON_PREFIX.length)
    : buttonId

  return humanize(bare)
}

/** A machine id as words: `report_slow_job` / `REPORT_SLOW_JOB` → `Report a slow job`. */
export function humanize(id: string): string {
  const words = id.replace(/[_.]+/g, " ").trim().toLowerCase()

  return words.charAt(0).toUpperCase() + words.slice(1)
}
