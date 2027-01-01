/** Draft editor, Publish tab: publish (+activate), versions (activate, roll back, retire), audit. */
import { useDraftContext } from "../model/context"
import { PublishPanel } from "./golive/PublishPanel"

/** The draft editor's Publish tab: the go-live panel for this draft. */
export default function PublishTab() {
  const { graphId, draft } = useDraftContext()

  return <PublishPanel graphId={graphId} draft={draft} />
}
