/**
 * Write a node and save its result automatically: every edit through this writer
 * sets the node's save target when it has none (a slot named after the node) and declares the
 * slot silently in the document, typed from the node; `refresh` re-types a slot only this node
 * fills (a new tool, new answers). Outside the draft canvas (no inline create) it only writes
 * the node.
 */
import type { JsonObject } from "@/shared/lib/json"

import { useEditorEnv } from "../env"
import { withSavedSlots, withSaveTarget, type AutoSaveInput } from "./save-slot"

/** How one write goes beyond the node: re-type its slot, mark it personal, other edits. */
export interface WriteOptions {
  refresh?: boolean
  personal?: boolean
  /** Other document changes to make with it (a response, a policy), applied first. */
  spec?: (spec: JsonObject) => JsonObject
}

/** Writes a node config, declaring its saved slot in the document on the way. */
export type NodeWriter = (next: JsonObject, options?: WriteOptions) => void

/** The step editor's node writer: every edit saves the node's result automatically. */
export function useNodeWriter(onChange: (config: JsonObject) => void): NodeWriter {
  const env = useEditorEnv()

  return (next: JsonObject, options: WriteOptions = {}) => {
    const inline = env.inline

    if (!inline) {
      onChange(next)

      return
    }

    const config = withSaveTarget({
      nodeId: env.nodeId,
      nodeType: env.nodeType,
      config: next,
      spec: env.spec,
    })
    const change = (spec: JsonObject) => {
      const base = options.spec ? options.spec(spec) : spec

      const input: AutoSaveInput = {
        nodeId: env.nodeId,
        nodeType: env.nodeType,
        config,
        spec: base,
        catalog: env.catalog,
      }

      if (options.refresh) input.refresh = true

      if (options.personal) input.personal = true

      return withSavedSlots(input, base)
    }

    // Only touch the document when something in it changes (most edits change the node only).
    if (options.spec || change(env.spec) !== env.spec) inline.editSpec(change)

    onChange(config)
  }
}
