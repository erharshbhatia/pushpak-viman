/**
 * Node type → its editor (engineering-standards rule 4: extend by registering). Adding a node
 * type to the engine means adding one definition under `nodes/` and one entry here; the typed
 * record fails the typecheck if a type of `NODE_TYPES` has no editor.
 */
import type { NodeTypeName } from "@/entities/flow"

import type { FieldsOf } from "../../model/editors/finding-words"
import type { NodeEditorDefinition } from "../../model/editors/types"
import { branchEditor, decideEditor, fetchEditor, setEditor } from "./nodes/data"
import {
  chooseEditor,
  collectEditor,
  confirmEditor,
  informEditor,
  respondEditor,
} from "./nodes/dialogue"
import { actEditor, agentEditor, extractEditor } from "./nodes/effects"
import {
  completeEditor,
  failEditor,
  handoffEditor,
  subgraphEditor,
  waitEventEditor,
  waitTimerEditor,
} from "./nodes/flow"

export const NODE_EDITORS: Readonly<Record<NodeTypeName, NodeEditorDefinition>> = {
  ACT: actEditor,
  AGENT: agentEditor,
  BRANCH: branchEditor,
  CHOOSE: chooseEditor,
  COLLECT: collectEditor,
  COMPLETE: completeEditor,
  CONFIRM: confirmEditor,
  DECIDE: decideEditor,
  EXTRACT: extractEditor,
  FAIL: failEditor,
  FETCH: fetchEditor,
  HANDOFF: handoffEditor,
  INFORM: informEditor,
  RESPOND: respondEditor,
  SET: setEditor,
  SUBGRAPH: subgraphEditor,
  WAIT_EVENT: waitEventEditor,
  WAIT_TIMER: waitTimerEditor,
}

const EDITORS_BY_NAME: Partial<Record<string, NodeEditorDefinition>> = NODE_EDITORS

/** The editor for a node type, or null for a type this release has no editor for. */
export function editorFor(type: string): NodeEditorDefinition | null {
  return EDITORS_BY_NAME[type] ?? null
}

/** A node type's panel fields, for the finding words' labels; none for a type with no editor. */
export const editorFieldsOf: FieldsOf = (type) => editorFor(type)?.fields ?? []
