/**
 * The node id of a saved node, renameable: "Rename" opens an
 * input checked against the id pattern and the other node ids; applying it renames the node
 * with every reference (edges, entry, defaults.on_prompt_expired, scenarios: model/graph/rename).
 */
import { useState } from "react"

import { cn } from "@/shared/lib/cn"
import { focusOnMount } from "@/shared/lib/focus-on-mount"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"

import * as look from "../../../model/editors/look"
import { nodeIdProblem } from "../../../model/graph/rename"

/** Renames a step's id, refusing one taken or not a valid id. */
export function RenameNode({
  nodeId,
  taken,
  onRename,
}: {
  nodeId: string
  /** Ids of the graph's other nodes. */
  taken: readonly string[]
  onRename?: (to: string) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)

  if (draft === null || !onRename) {
    return (
      <>
        <strong className="font-mono font-regular text-text" data-testid="node-id">
          {nodeId}
        </strong>
        {onRename && (
          <Button
            variant="link"
            size="sm"
            className="ms-2"
            data-testid="node-rename"
            title="Rename this node and every reference to it"
            onClick={() => setDraft(nodeId)}
          >
            Rename
          </Button>
        )}
      </>
    )
  }

  const problem = draft === nodeId ? null : nodeIdProblem({ id: draft, taken, current: nodeId })
  const apply = () => {
    if (problem || draft === nodeId) {
      if (draft === nodeId) setDraft(null)

      return
    }

    onRename(draft)
    setDraft(null)
  }

  return (
    <span className="node-rename mt-1.5 flex flex-wrap items-center gap-1.5">
      <Input
        className="min-w-0 flex-1 font-mono text-sm font-regular"
        aria-label="New node id"
        data-testid="node-rename-input"
        aria-invalid={problem !== null}
        ref={focusOnMount}
        value={draft}
        onChange={(e) => setDraft(e.target.value.trim())}
        onKeyDown={(e) => {
          if (e.key === "Enter") apply()

          if (e.key === "Escape") setDraft(null)
        }}
      />{" "}
      <Button
        variant="outline"
        size="sm"
        data-testid="node-rename-apply"
        disabled={problem !== null}
        onClick={apply}
      >
        Apply
      </Button>{" "}
      <Button variant="ghost" size="sm" onClick={() => setDraft(null)}>
        Cancel
      </Button>
      {problem && (
        <div className={cn(look.note.danger, "basis-full")} data-testid="node-rename-problem">
          {problem}
        </div>
      )}
      {!problem && draft !== nodeId && (
        <div className={cn(look.hint, "basis-full")}>
          Edges into it, the entry, prompt expiry and scenarios follow the new id.
        </div>
      )}
    </span>
  )
}
