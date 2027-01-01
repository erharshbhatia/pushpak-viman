/**
 * "Duplicate as a new workflow…" on the detail page: pick a version (the live one by default),
 * name the copy, and it opens as the new
 * workflow's draft. The id is generated from the name; every message stays as it is and the
 * copy gets its own way to start (`features/start-workflow/model/duplicate.ts`).
 */
import { useId, useState } from "react"
import { useNavigate } from "react-router-dom"

import { graphTitle } from "@/entities/flow"
import { defaultCopyVersion, VersionSelect } from "@/entities/version"
import { useStartFrom } from "@/features/start-workflow"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import { Button } from "@/shared/ui/button"
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/shared/ui/dialog"
import { Input } from "@/shared/ui/input"
import { Label } from "@/shared/ui/label"

import { Failure } from "./notices"

export function DuplicateDialog({ graph }: { graph: GraphOverview }) {
  const [open, setOpen] = useState(false)

  const hasSource = graph.versions.length > 0 || graph.draft_revision !== null

  if (!hasSource) return null

  return (
    <>
      <Button variant="outline" data-testid="duplicate-open" onClick={() => setOpen(true)}>
        Duplicate as a new workflow…
      </Button>
      {open ? <DuplicateForm graph={graph} onClose={() => setOpen(false)} /> : null}
    </>
  )
}

/** The dialog, mounted fresh on each open so the name and version start over. */
function DuplicateForm({ graph, onClose }: { graph: GraphOverview; onClose: () => void }) {
  const start = useStartFrom()
  const navigate = useNavigate()
  const [version, setVersion] = useState(defaultCopyVersion(graph))
  const [name, setName] = useState("")
  const nameId = useId()

  const title = graphTitle(graph)

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !start.isPending) onClose()
      }}
    >
      <DialogContent>
        <form
          data-testid="duplicate"
          className="flex min-h-0 flex-col"
          onSubmit={(e) => {
            e.preventDefault()

            if (!name.trim()) return

            start.mutate(
              {
                about: { name: name.trim() },
                kind: graph.kind,
                source: {
                  from: "copy",
                  graphId: graph.graph_id,
                  version: version === "draft" ? "draft" : Number(version),
                },
              },
              { onSuccess: (saved) => void navigate(routes.draft(saved.draft.graph_id)) },
            )
          }}
        >
          <DialogHeader>
            <DialogTitle>Duplicate as a new workflow</DialogTitle>
          </DialogHeader>
          <DialogBody>
            <div className="flex flex-col gap-1.5">
              {/* VersionSelect labels itself ("Version to copy"); this is its visible name. */}
              <span className="text-sm leading-xs font-medium text-text">Copy</span>
              <VersionSelect
                graph={graph}
                value={version}
                onChange={setVersion}
                testId="duplicate-version"
                className="w-full"
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={nameId}>Name of the copy</Label>
              <Input
                id={nameId}
                value={name}
                placeholder={`e.g. ${title} (copy)`}
                data-testid="duplicate-name"
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <DialogDescription>
              The copy keeps every message as it is and gets its own way to start, so it never
              clashes with {title}.
            </DialogDescription>
            {start.isError ? (
              <Failure error={start.error} title="Could not duplicate the workflow" />
            ) : null}
          </DialogBody>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />} disabled={start.isPending}>
              Cancel
            </DialogClose>
            <Button type="submit" disabled={!name.trim() || start.isPending}>
              {start.isPending ? "Creating…" : "Create the copy as a draft"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
