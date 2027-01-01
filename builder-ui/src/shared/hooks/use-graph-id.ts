import { useParams } from "react-router-dom"

/** The `:graphId` of the current route (every graph page has one). */
export function useGraphId(): string {
  const { graphId } = useParams()

  if (!graphId) throw new Error("route without :graphId")

  return graphId
}
