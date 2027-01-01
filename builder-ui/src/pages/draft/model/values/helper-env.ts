/** What every blank of a helper needs from the editor around it. */
import type { ScopeEntry } from "@/entities/flow"

import type { EditorEnv } from "../editors/types"

/** The field's id, path and locals, the scope it may read, and its expression check. */
export interface HelperEnv {
  id: string
  yamlPath: string
  locals: readonly string[]
  fields: readonly ScopeEntry[]
  check: (text: string) => ReturnType<EditorEnv["checkExpression"]>
}
