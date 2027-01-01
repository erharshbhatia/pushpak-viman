/**
 * Builds a node editor definition: its fields, and a component that renders them over the
 * node's config. Types whose form needs more than a field list (CHOOSE's answers) pass their
 * own component. The default component renders the main fields (the advanced ones are under
 * the panel's More options) and saves the node's result automatically.
 */
import type { ComponentType } from "react"

import { useNodeWriter } from "../../../model/editors/autofill/use-auto-save"
import type { NodeEditorDefinition, NodeEditorProps } from "../../../model/editors/types"
import { FieldsForm } from "../FieldsForm"

/** A node editor definition, drawn with FieldsForm unless it brings its own component. */
export function defineEditor(
  definition: Omit<NodeEditorDefinition, "Component">,
  Component?: ComponentType<NodeEditorProps>,
): NodeEditorDefinition {
  const main = definition.fields.filter((f) => !f.advanced)
  const Fields: ComponentType<NodeEditorProps> = ({ config, onChange }) => {
    const write = useNodeWriter(onChange)

    return <FieldsForm fields={main} scope={config} onChange={(next) => write(next)} base={[]} />
  }

  Fields.displayName = `${definition.type}Editor`

  return { ...definition, Component: Component ?? Fields }
}
