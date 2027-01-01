/**
 * Delete with reconnect: a node other nodes lead to is not
 * deleted silently. "2 steps lead here: ‘Ask: Which problem?’, ‘Split by status’. Send them to
 * [step] / leave them unconnected"; every node is called by its name and kind, never by its id
 * or its exit codes. The canvas tab then marks the nodes whose ways out changed or now lead
 * nowhere.
 */
import { useState } from "react"

import { friendlyOf } from "@/entities/flow"
import { Button } from "@/shared/ui/button"
import { OptionSelect } from "@/shared/ui/option-select"

import type { EdgeTargetOption, IncomingView } from "../../../model/editors/types"

/** Deletes the step, first asking where the edges into it should go. */
export function DeleteNode({
  nodeId,
  canvasId,
  incoming,
  targets,
  onDelete,
  startAsking = false,
  onCancel,
}: {
  /** The node's name (what the question calls it). */
  nodeId: string
  canvasId: string
  incoming: readonly IncomingView[]
  targets: readonly EdgeTargetOption[]
  /** `reconnectTo`: the canvas id the incoming edges move to, or null to leave them unconnected. */
  onDelete: (reconnectTo: string | null) => void
  /** Open on the question (the canvas's Delete key). */
  startAsking?: boolean
  /** Cancel closes the question (and, opened by the Delete key, the dialog). */
  onCancel?: () => void
}) {
  const [asking, setAsking] = useState(startAsking)
  const [to, setTo] = useState("")

  if (!asking) {
    return (
      <Button
        variant="outline"
        size="sm"
        className="border-danger-border text-danger-text hover:bg-danger-bg"
        data-testid="node-delete"
        onClick={() => (incoming.length === 0 ? onDelete(null) : setAsking(true))}
      >
        Delete step
      </Button>
    )
  }

  const sources = [...new Set(incoming.map((e) => e.sourceLabel))]
  const choices = targets.filter((t) => t.id !== canvasId)

  return (
    <div
      className="delete-reconnect flex flex-col gap-3 rounded-lg border border-danger-border bg-danger-bg px-4 py-3.5 font-sans text-sm"
      role="alertdialog"
      aria-label={`Delete ${nodeId}`}
      data-testid="delete-reconnect"
    >
      <p className="m-0 leading-5 text-danger-text">
        <strong className="font-semibold">
          Delete ‘{nodeId}’? {sources.length} step{sources.length === 1 ? " leads" : "s lead"} here:
        </strong>{" "}
        {sources.map((s) => `‘${s}’`).join(", ")}.
      </p>
      <div className="flex items-end gap-2">
        <label className="flex min-w-0 flex-1 flex-col gap-1.5 text-xs leading-xs font-medium text-text-secondary">
          Send {sources.length === 1 ? "it" : "them"} to{" "}
          <OptionSelect
            className="w-full font-regular"
            aria-label="Reconnect to"
            data-testid="delete-reconnect-target"
            value={to}
            onValueChange={setTo}
            options={[
              { value: "", label: "— pick a step —" },
              ...choices.map((t) => ({
                value: t.id,
                label: `${t.label} · ${friendlyOf(t.type).title}`,
              })),
            ]}
          />
        </label>{" "}
        <Button
          variant="outline"
          size="sm"
          className="border-danger-border text-danger-text hover:bg-danger-bg"
          data-testid="delete-reconnect-apply"
          disabled={to === ""}
          onClick={() => onDelete(to)}
        >
          Send there and delete
        </Button>
      </div>
      <div className="flex flex-row-reverse flex-wrap justify-start gap-2">
        <Button
          variant="outline"
          size="sm"
          className="border-danger-border text-danger-text hover:bg-danger-bg"
          data-testid="delete-unconnected"
          onClick={() => onDelete(null)}
        >
          Delete, leave {sources.length === 1 ? "it" : "them"} unconnected
        </Button>{" "}
        <Button
          variant="outline"
          size="sm"
          data-testid="delete-cancel"
          onClick={() => {
            setAsking(false)
            onCancel?.()
          }}
        >
          Cancel
        </Button>
      </div>
    </div>
  )
}
