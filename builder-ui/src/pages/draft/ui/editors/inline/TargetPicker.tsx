/**
 * The edge target picker: nodes grouped
 * by what kind of step they are (in plain words), each with its description (or its first
 * message) after its name, the edited node itself left out unless the edge already loops to
 * it, and "+ new step here…", which adds a step of a chosen kind below the edited one and
 * targets it: the commonest kinds are one-action entries, "another kind…" prefills the name; the id is made from it.
 *
 * In a main workflow, "End the conversation" sends the exit to
 * the shared "Conversation ended" ending, made the first time it is picked: no Finish card to
 * add, no outcome to type. ("Show the main menu" is not offered: no graph node can show the
 * conversation's menu.)
 */
import { useState } from "react"

import {
  friendlyOf,
  CONVERSATION_END,
  CONVERSATION_END_TITLE,
  conversationEndConfig,
  offersConversationEnd,
  newStepName,
  QUICK_KINDS,
  NODE_TYPES,
  slugOf,
  uniqueId,
} from "@/entities/flow"
import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { OptionSelect, type SelectEntry } from "@/shared/ui/option-select"

import { useEditorEnv } from "../../../model/editors/env"
import { conversationEndTarget, groupTargets } from "../../../model/editors/inline/targets"
import * as look from "../../../model/editors/look"
import type { EdgeTargetOption } from "../../../model/editors/types"

const END = "\u0000end"
const KIND_NODE = "\u0000kind"
const QUICK = "\u0000quick:"

const DESCRIPTION_CHARS = 48

function short(text: string): string {
  const line = text.replace(/\s+/g, " ").trim()

  return line.length > DESCRIPTION_CHARS ? `${line.slice(0, DESCRIPTION_CHARS - 1)}…` : line
}

/** Picks the step an edge goes to, or creates a new step for it. */
export function TargetPicker({
  value,
  targets,
  onChange,
  onCreated,
  label,
  context,
  testId,
  emptyLabel,
}: {
  value: string
  targets: readonly EdgeTargetOption[]
  onChange: (id: string) => void
  /**
   * A step made here, joined at once. Pickers that only hold a choice until a "Connect" button
   * (an exit still to be added) pass this to complete the connection in the same gesture, so the
   * new step never sits unconnected; others leave it out and `onChange` connects it.
   */
  onCreated?: (id: string) => void
  label: string
  /** The way out this picks for ("If Yes"): a step made here is named from it. */
  context?: string
  testId?: string
  /** Keeps an empty choice that means "no edge" (e.g. "— anything else —", BRANCH routing). */
  emptyLabel?: string
}) {
  const env = useEditorEnv()
  const createNode = env.inline?.createNode
  const reveal = env.inline?.reveal
  const [creating, setCreating] = useState(false)
  const [type, setType] = useState<string>("RESPOND")
  const [typed, setTyped] = useState<string | null>(null)
  const known = targets.some((t) => t.id === value)
  const chosen = targets.find((t) => t.id === value)
  const runnable = env.catalog.nodeTypes.flatMap((t) => (t.runnable ? [t.type] : []))
  const kinds = NODE_TYPES.filter((t) => runnable.length === 0 || runnable.includes(t))
  // The name is prefilled from the way out (visible, editable); the id is generated, never shown.
  const suggested = newStepName(
    context,
    targets.map((t) => t.label),
  )
  const name = typed ?? suggested
  const id = uniqueId(
    slugOf({ name: name.trim() || suggested, fallback: "step" }),
    targets.flatMap((t) => [t.id, t.nodeId ?? t.id]),
  )
  const quick = QUICK_KINDS.filter((k) => kinds.includes(k))
  const existingEnd = conversationEndTarget(targets)
  // Offered while the exit does not already end there (then the ending is the chosen option).
  const offerEnd =
    offersConversationEnd(env.spec) &&
    (existingEnd !== undefined || createNode !== undefined) &&
    existingEnd?.id !== value
  const endConversation = () => {
    if (existingEnd) {
      onChange(existingEnd.id)

      return
    }

    const endId = uniqueId(
      CONVERSATION_END,
      targets.flatMap((t) => [t.id, t.nodeId ?? t.id]),
    )
    const created = createNode?.({
      type: "COMPLETE",
      id: endId,
      title: CONVERSATION_END_TITLE,
      config: conversationEndConfig(),
    })

    if (created) (onCreated ?? onChange)(created)
  }

  // One gesture: the step is made, the way out joined to it, and the step opened to fill in.
  const newHere = (kind: string) => {
    if (!createNode) return

    const title = newStepName(
      context,
      targets.map((t) => t.label),
    )
    const taken = targets.flatMap((t) => [t.id, t.nodeId ?? t.id])
    const made = createNode({
      type: kind,
      id: uniqueId(slugOf({ name: title, fallback: "step" }), taken),
      title,
    })

    if (!made) return

    ;(onCreated ?? onChange)(made)
    reveal?.(made)
  }

  const entries: SelectEntry[] = []

  if (emptyLabel !== undefined || !value) {
    entries.push({ value: "", label: emptyLabel ?? "— pick a step —" })
  }

  if (value && !known) entries.push({ value, label: "A step that no longer exists" })

  for (const [group, options] of groupTargets({ targets, self: env.nodeId, value })) {
    entries.push({
      group,
      options: options.map((t) => {
        const loops = t.id === value && (t.id === env.nodeId || t.nodeId === env.nodeId)
        const back = loops ? " (back to itself)" : ""
        const description = t.description ? ` — ${short(t.description)}` : ""

        return {
          value: t.id,
          label: <span title={t.description}>{`${t.label}${back}${description}`}</span>,
        }
      }),
    })
  }

  if (offerEnd) entries.push({ value: END, label: "End the conversation" })

  // Each kind is named on its own option, one action each; never assumed silently.
  if (createNode) {
    for (const k of quick) {
      entries.push({ value: `${QUICK}${k}`, label: `＋ new: ${friendlyOf(k).title}` })
    }

    entries.push({ value: KIND_NODE, label: "＋ new step of another kind…" })
  }

  return (
    <span className="target-picker flex min-w-0 flex-1 flex-col gap-1">
      <OptionSelect
        className="w-full font-regular"
        aria-label={label}
        value={value}
        data-testid={testId}
        onValueChange={(next) => {
          if (next.startsWith(QUICK)) newHere(next.slice(QUICK.length))
          else if (next === KIND_NODE) setCreating(true)
          else if (next === END) endConversation()
          else onChange(next)
        }}
        options={entries}
      />
      {chosen?.description && (
        <span
          className={cn("target-description", look.hint)}
          data-testid={testId ? `${testId}-description` : undefined}
        >
          {" "}
          {short(chosen.description)}
        </span>
      )}
      {creating && createNode && (
        <span
          className="target-new flex flex-wrap items-center gap-1.5"
          data-testid={testId ? `${testId}-new` : undefined}
        >
          <OptionSelect
            className="min-w-0 flex-1 font-regular"
            aria-label="Kind of step"
            value={type}
            data-testid={testId ? `${testId}-new-type` : undefined}
            onValueChange={setType}
            options={kinds.map((t) => ({ value: t, label: friendlyOf(t).title }))}
          />{" "}
          <Input
            className="min-w-0 flex-1 font-regular"
            aria-label="Name of the new step"
            data-testid={testId ? `${testId}-new-id` : undefined}
            value={name}
            onChange={(e) => setTyped(e.target.value)}
          />{" "}
          <Button
            variant="outline"
            size="sm"
            data-testid={testId ? `${testId}-new-create` : undefined}
            onClick={() => {
              const created = createNode({ type, id, title: name.trim() || suggested })

              if (created) {
                ;(onCreated ?? onChange)(created)
                reveal?.(created)
              }

              setCreating(false)
              setTyped(null)
            }}
          >
            Add
          </Button>{" "}
          <Button variant="ghost" size="sm" onClick={() => setCreating(false)}>
            Cancel
          </Button>
        </span>
      )}
    </span>
  )
}
