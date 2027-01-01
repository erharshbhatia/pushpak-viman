import type { GraphKind } from "@/shared/api/builder/dto"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import type { JsonObject } from "@/shared/lib/json"

/** What every settings panel reads: the whole working document and the scope around it. */
export interface PanelProps {
  spec: JsonObject
  onChange: (spec: JsonObject) => void
  scope: SettingsScope
}

/** What the panels know besides the document: the graph, the catalog and the tenant. */
export interface SettingsScope {
  graphId: string
  kind: GraphKind
  /** The graph document schema, for help and enum options (undefined while loading). */
  schema: PydanticSchema | undefined
  /** Template filters of the sandbox (`GET /catalog/filters`). */
  filters: readonly string[]
  /** Type expressions to suggest: primitives, catalog types, `local.*`. */
  typeOptions: readonly string[]
  nodeIds: readonly string[]
  /** Node id → its name (the author's name, else the id), for pickers that list nodes. */
  nodeNames: Readonly<Record<string, string>>
  /** The tenant's channels (upper case, internal ones dropped). */
  channels: readonly string[]
}
