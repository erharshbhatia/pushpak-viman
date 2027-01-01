/** The flow canvas with its catalog words loaded: what a page renders. */
import { ErrorAlert } from "@/shared/ui/error-details"

import { useFlowVocabulary } from "../model/use-flow-vocabulary"
import { FlowCanvas, type FlowCanvasProps } from "./FlowCanvas"

export type FlowViewProps = Omit<FlowCanvasProps, "vocabulary">

/** Loads the catalog words, then draws the flow canvas; an error or a wait shows instead. */
export function FlowView(props: FlowViewProps) {
  const words = useFlowVocabulary()

  if (words.status === "error")
    return <ErrorAlert error={words.error} title="Could not load the catalog" />

  if (words.status === "pending") return <div className="muted">Loading the catalog…</div>

  return <FlowCanvas {...props} vocabulary={words.vocabulary} />
}
