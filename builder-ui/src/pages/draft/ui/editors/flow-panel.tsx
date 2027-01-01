/**
 * The node panel on the flow canvas as `model/use-flow-panel.ts` describes it: why the editor
 * catalog could not load, that it is loading, or the `NodeEditorPanel` with the canvas's side
 * column.
 */
import type { ReactNode } from "react"

import type { SideExtras } from "@/features/flow-canvas"
import { ErrorAlert } from "@/shared/ui/error-details"

import type { FlowPanelView } from "../../model/use-flow-panel"
import { NodeEditorPanel } from "./NodeEditorPanel"

/** The panel a view shows, below the canvas's read-out (`FlowCanvas` `details`). */
export function flowPanel(view: FlowPanelView | null, side: SideExtras): ReactNode {
  if (!view) return null

  if (view.status === "error")
    return (
      <aside className="node-panel">
        <ErrorAlert error={view.error} title="Could not load the editor catalog" />
      </aside>
    )

  if (view.status === "pending") return <aside className="node-panel muted">Loading editors…</aside>

  return <NodeEditorPanel key={view.panel.canvasId} {...view.panel} side={side} />
}
