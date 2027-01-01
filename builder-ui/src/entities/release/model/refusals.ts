import { BAD_RESPONSE, HTTP_ERROR, NETWORK } from "@/shared/api/builder/errors"
/**
 * Every error code the builder API answers with, in plain language: what happened and what to
 * do next. Codes come from the engine's `RefusalCode` (application/builder/results.py, 422
 * refusals), the problem codes of `entrypoints/api/problems.py` (404, 409, 412, 403, ...), and
 * the client's own (`NETWORK`, `HTTP_ERROR`, `BAD_RESPONSE`, shared/api/builder/errors.ts). The
 * API's `detail` is always shown next to this: it names the version, intent or check concerned.
 */
import { lookup } from "@/shared/lib/guards"

/** A refusal in plain words: what it is, what it means, and what to do. */
export interface Explanation {
  title: string
  /** What the refusal means. */
  meaning: string
  /** What the author can do about it. */
  action: string
}

/** Refusal code → its explanation. */
export const EXPLANATIONS = {
  // Refusals (422) from the lifecycle and publish rules.
  REFUSED: {
    title: "Not allowed",
    meaning:
      "A lifecycle rule forbids this: for example the version is already retired, is the active version, is a subgraph (no active version), or another activation is running.",
    action:
      "Read the reason below; activate another version first, or retry if another activation was in progress.",
  },
  INVALID: {
    title: "The draft does not validate",
    meaning:
      "Validation found errors for the target environment, so it cannot be checked or published.",
    action: "Fix the errors listed below (Canvas and Settings tabs), save, and try again.",
  },
  NO_SCENARIOS: {
    title: "No scenarios",
    meaning: "Publishing needs at least one scenario that passes.",
    action: "Add a scenario in the Scenarios tab, save it, and run a check.",
  },
  CHECK_MISSING: {
    title: "No check of this revision",
    meaning:
      "No scenario check ran on the draft exactly as it is saved now: none was requested, or a later save made the last one stale.",
    action: "Run a check in the Scenarios tab and wait for it to pass.",
  },
  CHECK_PENDING: {
    title: "The check is still running",
    meaning: "The scenario check of this revision is queued or running.",
    action: "Wait for it to finish (the Scenarios tab follows it), then publish.",
  },
  CHECK_FAILED: {
    title: "The check did not pass",
    meaning: "The scenario check of this revision finished FAILED or ERROR.",
    action:
      "Open its report in the Scenarios tab, fix the draft or the scenarios, save, and check again.",
  },
  NOT_ACTIVATABLE: {
    title: "Subgraphs have no active version",
    meaning: "Only root graphs are activated; callers pin a subgraph as id@version.",
    action: "Publish without activating; point callers at the new version in their SUBGRAPH nodes.",
  },
  KIND_MISMATCH: {
    title: "Wrong graph kind",
    meaning: "The kind asked for differs from the kind this graph id is stored with.",
    action: "Use the stored kind (root or subgraph), or pick a new graph id.",
  },
  INTENT_CLASH: {
    title: "Intent already served",
    meaning: "Activating this version would make two active root graphs declare the same intent.",
    action:
      "Remove or rename the intent, or retire/replace the other graph’s active version first.",
  },
  PINNED_IN_SETTINGS: {
    title: "Pinned in engine settings",
    meaning:
      "The conversation layer starts this version by its pinned reference (a special graph in the engine settings), so it cannot be retired.",
    action: "Pin another version in the engine settings first.",
  },
  NOT_PREVIEWABLE: {
    title: "Cannot preview this",
    meaning:
      "No preview world can be built for this target: its graphs did not load, a subgraph lacks a required input or a caller that pins it, or the start intent is not one it serves.",
    action:
      "Fix what the message names (inputs, caller or start intent), then start the preview again.",
  },
  PREVIEW_LIMIT: {
    title: "Too many test chats are open",
    meaning:
      "This server runs only a few test chats at a time, or this test chat has reached its length.",
    action:
      "Close a test chat you no longer need (“Close the oldest and start” does it for you), then start again.",
  },
  // Problem codes.
  NOT_FOUND: {
    title: "Not found",
    meaning:
      "The draft, version or check does not exist (it may have been published, deleted or never stored).",
    action: "Reload the page.",
  },
  CONFLICT: {
    title: "Changed meanwhile",
    meaning:
      "Someone else saved, published or deleted this draft after you loaded it; nothing was changed.",
    action: "Reload the draft and try again.",
  },
  PRECONDITION_FAILED: {
    title: "Out of date",
    meaning: "The revision this request was based on is no longer the current one.",
    action: "Reload the draft and try again.",
  },
  PRECONDITION_REQUIRED: {
    title: "Revision missing",
    meaning: "The request did not say which draft revision it was based on.",
    action: "Reload the page; if it persists, report it as a builder UI bug.",
  },
  BAD_REQUEST: {
    title: "Invalid request",
    meaning: "The API could not read the request (see the fields listed).",
    action: "Report it as a builder UI bug if it was not caused by a value you typed.",
  },
  NOT_LOCAL: {
    title: "Local only",
    meaning: "The builder API only answers requests from this machine.",
    action: "Open the builder UI on the machine that runs the engine (through the dev proxy).",
  },
  CROSS_SITE: {
    title: "Blocked as cross-site",
    meaning:
      "The request did not come from the builder UI (a required header or origin was missing).",
    action: "Use the builder UI through its dev server.",
  },
  UNSUPPORTED_MEDIA_TYPE: {
    title: "Not JSON",
    meaning: "The API only accepts JSON request bodies.",
    action: "Report it as a builder UI bug.",
  },
  TOO_LARGE: {
    title: "Too large",
    meaning: "The request body exceeds the size the builder API accepts.",
    action: "Make the draft smaller (split it into subgraphs).",
  },
  METHOD_NOT_ALLOWED: {
    title: "Not supported",
    meaning: "The API does not support this operation on that address.",
    action: "Report it as a builder UI bug.",
  },
  INTERNAL: {
    title: "Engine error",
    meaning: "The engine failed while handling the request.",
    action: "Retry; if it persists, check the engine-api log.",
  },
  [NETWORK]: {
    title: "No connection",
    meaning: "The builder API could not be reached.",
    action: "Check that engine-api is running with the builder enabled.",
  },
  [HTTP_ERROR]: {
    title: "Unexpected answer",
    meaning: "The API answered with an error that is not a builder problem.",
    action: "Retry; check the engine-api log.",
  },
  [BAD_RESPONSE]: {
    title: "Unreadable answer",
    meaning: "The API answered with something that is not JSON.",
    action: "Check that the proxy points at engine-api.",
  },
} satisfies Record<string, Explanation>

/**
 * The same codes as a preview session answers them: a preview reuses the builder's
 * codes, but `REFUSED`, `NOT_FOUND`, `CONFLICT` and `INVALID` mean something specific there.
 * `NOT_PREVIEWABLE` and `PREVIEW_LIMIT` are only previews' and live in `EXPLANATIONS`.
 */
export const PREVIEW_EXPLANATIONS = {
  REFUSED: {
    title: "The test chat was refused",
    meaning:
      "Test chats are not set up on this server, the AI service is not set up, or the test system turned down the update you sent (for example, an update about something the chat has not created yet).",
    action:
      "If test chats are not set up, ask your administrator. If an update was turned down, let the chat reach the step that creates the request first, then send the update.",
  },
  NOT_FOUND: {
    title: "This test chat has ended",
    meaning:
      "It was closed, it ended after being idle, or the server restarted; or the version or the changes it should run are gone.",
    action: "Start a new test chat. To try your changes, check the workflow still has them.",
  },
  CONFLICT: {
    title: "Your changes moved on",
    meaning: "Someone saved newer changes while the test chat was starting.",
    action: "Start the test chat again: it uses the latest saved changes.",
  },
  INVALID: {
    title: "This draft cannot run yet",
    meaning:
      "A test chat can run a draft that still has problems, except one customers cannot start, or one where an action that changes something in a system could be sent twice or without the customer’s yes.",
    action: "Run validation to see what to fix, save, and try again.",
  },
  BAD_REQUEST: {
    title: "That value could not be used",
    meaning: "For example, a time to jump ahead that is zero, unreadable or more than 30 days.",
    action: "Correct the value you typed (a time such as 15m, 2h or 1d) and try again.",
  },
} satisfies Record<string, Explanation>

/** Where the fix for a refused test chat is: Settings (how customers start it) or one card. */
type FixPlace = { kind: "settings"; label: string } | { kind: "node"; node: string; label: string }

/** A refused test chat explained, with where its fix is. */
interface PreviewInvalid extends Explanation {
  fix: FixPlace | null
}

interface Finding {
  code: string
  message: string
  yaml_path: string
}

const nodeOf = (path: string): string | null => /^nodes\.([^.[\]]+)/.exec(path)?.[1] ?? null

/**
 * Why a test chat of a draft was refused (422 `INVALID`), from the findings that block it, with
 * the place to fix it (null when no card or setting is named). `name` turns a node id into the
 * card's name.
 */
export function previewInvalid(
  findings: readonly Finding[],
  name: (node: string) => string,
): PreviewInvalid {
  const start = findings.find((d) => d.code === "V013")

  if (start) {
    const part = /SUBGRAPH|interface/.test(start.message)

    return part
      ? {
          title: "This reusable part has no ending yet",
          meaning: "A test chat runs a reusable part to one of its endings, and it has none.",
          action: "Add a Finish card on the canvas, save, and try again.",
          fix: null,
        }
      : {
          title: "Customers have no way to start it yet",
          meaning:
            "A test chat starts the way a customer would: by saying something this workflow is for.",
          action: "Add at least one thing a customer might say to start it, save, and try again.",
          fix: { kind: "settings", label: "Open “How customers start this”" },
        }
  }

  const write = findings.find((d) => d.code === "V009" || d.code === "V008")

  if (write) {
    const node = nodeOf(write.yaml_path) ?? /node '([^']+)'/.exec(write.message)?.[1] ?? null
    const card = node ? `‘${name(node)}’` : "the action card"
    const fix: FixPlace | null = node ? { kind: "node", node, label: `Open ${card}` } : null

    if (write.code === "V008")
      return {
        title: "An action is on the wrong kind of step",
        meaning: `${card} changes something in a system, so a test chat cannot run it as a look-up (or the other way round).`,
        action: `Open ${card}, pick an action of the right kind, save, and try again.`,
        fix,
      }

    if (/confirmation/.test(write.message))
      return {
        title: "An action needs the customer’s yes first",
        meaning: `${card} changes something in a system, and it asks for the customer’s yes before it runs.`,
        action: `Add a yes/no question before ${card}, save, and try again.`,
        fix,
      }

    return {
      title: "An action could be sent twice",
      meaning: `${card} changes something in a system, and nothing tells one request apart from the next.`,
      action: `Open ${card}, choose what makes a request the same one (“Duplicates”), save, and try again.`,
      fix,
    }
  }

  const shape = findings.find((d) => d.code === "V001")

  if (shape) {
    const node = nodeOf(shape.yaml_path)

    return {
      title: "Part of the workflow is not filled in yet",
      meaning: node
        ? `‘${name(node)}’ is missing something a test chat needs to run it.`
        : "Something a test chat needs is missing.",
      action: "Run validation to see exactly what to fill in, save, and try again.",
      fix: node ? { kind: "node", node, label: `Open ‘${name(node)}’` } : null,
    }
  }

  const why = PREVIEW_EXPLANATIONS.INVALID

  return { ...why, fix: null }
}

/** The explanation of a preview session's answer (falls back to the builder's). */
export function explainPreview(code: string): Explanation {
  return lookup(PREVIEW_EXPLANATIONS, code) ?? explain(code)
}

/** The explanation for `code` (an unknown code gets a generic one). */
export function explain(code: string): Explanation {
  return (
    lookup(EXPLANATIONS, code) ?? {
      title: code,
      meaning: "The API refused the request.",
      action: "Read the reason below.",
    }
  )
}
