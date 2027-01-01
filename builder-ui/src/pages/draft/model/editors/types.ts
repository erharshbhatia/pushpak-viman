/**
 * Typed contracts of the node editors. Each node type has one editor definition in
 * `ui/editors/nodes/`, registered by type in `ui/editors/registry.ts`. A definition lists its
 * fields as `FieldDef`s: a path inside the node's config and the widget that edits it (CEL with
 * live checks, a duration, a tool, a response, a ctx path, a map, ...). Widgets read and write
 * only their own path, so every key no editor knows is written back unchanged (lossless round
 * trip).
 */
import type { ComponentType } from "react"

import type {
  EditorCatalog,
  FieldPlan,
  JsonPath,
  NodeProperties,
  NodeTypeName,
  OutgoingLabel,
} from "@/entities/flow"
import type { Diagnostic, FieldCheck } from "@/shared/api/builder/dto"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import type { CheckExpressionInput, CheckTemplateInput } from "../field-checks"
import type { InlineActions } from "./inline/actions"

/** Ids a node refers to by name, declared elsewhere in the document. */
export type RefSource = "response" | "prompt" | "policy"

/** Where a map editor takes its suggested keys from (relative paths are inside the same object). */
export type KeySuggestion =
  | { from: "toolInputs"; toolPath: JsonPath }
  | { from: "subgraphInputs"; graphPath: JsonPath }
  | { from: "interfaceOutputs" }
  | { from: "ctxSlots" }

interface FieldBase {
  /** Inside the containing object (the node config, or a nested object's item). */
  path: JsonPath
  label: string
  help?: string
  /** Shown only when this holds for the containing object (e.g. CHOOSE's two modes). */
  visible?: (scope: JsonObject) => boolean
  /**
   * Rarely needed or derived: edited under the panel's collapsed "More options", not
   * in the node's main form.
   */
  advanced?: boolean
}

/** A field of a node editor, by kind, with what that kind needs. */
export type FieldDef =
  | (FieldBase & { kind: "text"; placeholder?: string })
  | (FieldBase & { kind: "longtext" })
  | (FieldBase & { kind: "number"; integer?: boolean })
  | (FieldBase & { kind: "boolean" })
  | (FieldBase & { kind: "enum"; options?: readonly string[] })
  | (FieldBase & { kind: "enumList"; options?: readonly string[] })
  | (FieldBase & { kind: "stringList"; itemLabel: string })
  | (FieldBase & { kind: "cel"; locals?: readonly string[]; placeholder?: string })
  /** A CEL value with modes (Text, Number, Yes/No, saved field, parameter, formula). */
  | (FieldBase & {
      kind: "value"
      expectedType?: string
      locals?: readonly string[]
      modes?: readonly ("text" | "number" | "bool" | "field" | "param" | "formula")[]
    })
  | (FieldBase & { kind: "reasonCodes" })
  | (FieldBase & { kind: "idempotencyKey" })
  | (FieldBase & {
      kind: "budget"
      presets: Readonly<Record<"small" | "medium" | "large", number>>
      unit: string
    })
  | (FieldBase & { kind: "confidence" })
  | (FieldBase & { kind: "duration"; literalOnly?: boolean })
  | (FieldBase & { kind: "intOrExpr" })
  | (FieldBase & { kind: "ctxPath"; allowWholeContext?: boolean })
  | (FieldBase & { kind: "ref"; source: RefSource; perItem?: boolean })
  | (FieldBase & { kind: "typeRef"; localOnly?: boolean })
  | (FieldBase & { kind: "tool"; access: "READ" | "WRITE" })
  | (FieldBase & { kind: "toolList"; access: "READ" })
  | (FieldBase & { kind: "subgraph" })
  | (FieldBase & { kind: "eventSource"; role: "wait" | "correlation" })
  | (FieldBase & { kind: "hintList" })
  | (FieldBase & { kind: "outcome" })
  | (FieldBase & {
      kind: "celMap"
      keyLabel: string
      keys?: KeySuggestion
      locals?: readonly string[]
      /** The names are the author's own: lowercase letters, digits and `_` (`AGENT.input`). */
      plainNames?: boolean
    })
  | (FieldBase & { kind: "refMap"; source: RefSource; keyLabel: string; integerKeys?: boolean })
  | (FieldBase & { kind: "fieldSpecMap"; keyLabel: string })
  | (FieldBase & {
      kind: "object"
      fields: readonly FieldDef[]
      newValue?: JsonObject
      /** Plain words for what the object holds; its raw fields then sit behind "Show formula". */
      reveal?: string
    })
  | (FieldBase & {
      kind: "objectMap"
      keyLabel: string
      fields: readonly FieldDef[]
      newValue: JsonObject
    })
  | (FieldBase & {
      kind: "objectList"
      itemLabel: string
      fields: readonly FieldDef[]
      newValue: JsonObject
    })

export type FieldKind = FieldDef["kind"]
export type FieldOf<K extends FieldKind> = Extract<FieldDef, { kind: K }>

/** What every widget of the edited node can read: document, catalog, node and checks. */
export interface EditorEnv {
  graphId: string
  /** The working document (unsaved edits included): scope for checks and pickers. */
  spec: JsonObject
  catalog: EditorCatalog
  nodeId: string
  /**
   * The id the node has in `spec`: a node not saved yet is keyed there
   * by the id its first save will give it, not by its canvas id. Absent: `nodeId`.
   */
  documentId?: string
  nodeType: string
  /** Last validation's diagnostics for this node, keyed by path inside it (`guard`, ``). */
  diagnostics: ReadonlyMap<string, Diagnostic[]>
  checkExpression: (input: CheckExpressionInput) => Promise<FieldCheck>
  checkTemplate: (input: CheckTemplateInput) => Promise<FieldCheck>
  /** Inline create: edit the document's other sections, add nodes. Absent: not offered. */
  inline?: InlineActions
  /**
   * A node's name by its id or canvas id (`entities/flow/model/node-names.ts`): editors that mention
   * another node call it by this, never by its id. Absent outside the canvas: words from the id.
   */
  nameOf?: (nodeId: string) => string | undefined
}

/** What a field widget gets: its field, value, path and where to write. */
export interface WidgetProps<F extends FieldDef = FieldDef> {
  field: F
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
  /** Absolute path inside the node config (diagnostics, yaml_path of checks). */
  path: JsonPath
  /** The object holding this field (sibling values, e.g. the tool of an input map). */
  scope: JsonObject
  /** Element id for the label. */
  inputId: string
}

/** A node's outgoing edges, for editors that route (CHOOSE answers) or read them. */
export interface EdgeAccess {
  labels: OutgoingLabel[]
  onEdges: (labels: OutgoingLabel[]) => void
  targets: readonly EdgeTargetOption[]
}

/** What a node editor gets: the node and its config, and where to write it. */
export interface NodeEditorProps {
  nodeId: string
  config: JsonObject
  onChange: (config: JsonObject) => void
  /** The node's edges (absent in unit renders without a canvas). */
  edges?: EdgeAccess
}

/** What an editor's own "where it goes" section edits (exits as fixed plain rows). */
export interface ExitsEditorProps extends EdgeAccess {
  nodeId: string
  config: JsonObject
  onConfig: (config: JsonObject) => void
}

/** A node an edge can lead to, for the target pickers. */
export interface EdgeTargetOption {
  /** Canvas id. */
  id: string
  /** What to show: the node's name (`entities/flow/model/node-names.ts`), never its id. */
  label: string
  /** The node id (or the id a new node will be saved under), when it differs from the canvas id. */
  nodeId?: string
  type: string
  /** The node's description, or its first message (target picker). */
  description?: string
}

/** An edge into the node being deleted, by its source step and label. */
export interface IncomingView {
  /** Canvas id of the source node. */
  source: string
  /** What to show for it: its name (`entities/flow/model/node-names.ts`). */
  sourceLabel: string
  label: string
}

/** What a routing editor edits: the node's config and its outgoing edges together. */
export interface RoutingEditorProps {
  nodeId: string
  config: JsonObject
  onConfig: (config: JsonObject) => void
  labels: OutgoingLabel[]
  onEdges: (labels: OutgoingLabel[]) => void
  targets: readonly EdgeTargetOption[]
}

/** A node type's editor: its fields, summary and optional own component. */
export interface NodeEditorDefinition {
  type: NodeTypeName
  /** One line on what the node does (graph-format §6.4). */
  summary: string
  fields: readonly FieldDef[]
  /** Common fields this type requires (WAIT_EVENT's `timeout`). */
  requiredCommon?: readonly ("timeout" | "guard")[]
  /** Edge labels this config adds beyond the catalog's (`option.<id>`, `hint.<source>`). */
  edgeLabels?: (config: JsonObject) => string[]
  /**
   * A type whose config and edges are one editor (BRANCH: route by conditions or by a field's
   * value): it replaces the type's fields and the generic edge editor in the panel.
   */
  routing?: ComponentType<RoutingEditorProps>
  /** Its own "where it goes" rows (CHOOSE: one per answer); else the generic exit rows. */
  Exits?: ComponentType<ExitsEditorProps>
  Component: ComponentType<NodeEditorProps>
}

/** An edge label a node may have, marked required or common. */
export interface LabelOption {
  label: string
  required: boolean
  common: boolean
}

/** What the step panel needs: the node, its ways out, the document, the catalog and the checks. */
export interface NodePanelData {
  graphId: string
  spec: JsonObject
  catalog: EditorCatalog
  /** Canvas id; for a node not saved yet, its label becomes the node id on save. */
  canvasId: string
  /** The node's id in `spec`; absent: its label or canvas id. */
  documentId?: string | null
  type: string
  properties: NodeProperties
  isNew: boolean
  plan: readonly FieldPlan[]
  labels: OutgoingLabel[]
  targets: readonly EdgeTargetOption[]
  diagnostics: readonly Diagnostic[]
  checkExpression: (input: CheckExpressionInput) => Promise<FieldCheck>
  checkTemplate: (input: CheckTemplateInput) => Promise<FieldCheck>
  onProperties: (properties: NodeProperties) => void
  onEdges: (labels: OutgoingLabel[]) => void
  /** `reconnectTo`: where edges into the node move, or null to leave them unconnected. */
  onDelete: (reconnectTo: string | null) => void
  onClose: () => void
  /** Inline create and safe editing; absent outside the draft canvas. */
  inline?: InlineActions
  /** Rename a saved node with every reference to it. */
  onRename?: (to: string) => void
  /** Edges from other nodes into this one (asked about before a delete). */
  incoming?: readonly IncomingView[]
  /**
   * A node's name by canvas id or node id (`entities/flow/model/node-names.ts`): the header shows this
   * node's name (its derived name until the author types one), and editors name other nodes by it.
   */
  nameOf?: (nodeId: string) => string | undefined
}
