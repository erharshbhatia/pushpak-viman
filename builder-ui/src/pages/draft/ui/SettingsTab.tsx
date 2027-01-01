/** Draft editor, Settings tab: the graph-level sections of the draft. */
import { useDraftContext } from "../model/context"
import { SettingsEditor } from "./settings/SettingsEditor"

export default function SettingsTab() {
  const { graphId, draft } = useDraftContext()

  return <SettingsEditor graphId={graphId} draft={draft} />
}
