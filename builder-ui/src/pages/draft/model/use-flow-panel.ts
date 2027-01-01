/**
 * The node editor panel on the flow canvas: the same `NodeEditorPanel` (and through it
 * every per-type editor in `pages/draft/ui/editors/**`, the exit rows, conditions and guard) the old canvas
 * tab opens, wired to the working document instead of a canvas's own state. The flow canvas holds
 * no graph state, so every panel change is a pure document edit (`entities/flow/model/flow-edits.ts`, `rename.ts`)
 * stored through the draft session with undo (`flow-history.ts`):
 *
 * - settings: `withNodeProperties` (decoded as a save decodes them; see `held-properties.ts` for
 *   what the panel shows while a field is typed or does not decode yet);
 * - exits, labels and conditions: `withOutgoing`;
 * - inline create: another part of the document (`editSpec`), "+ new step here"
 *   (`addNode`, placed by the canvas) and "Add a lookup before it" (`insertNodeBefore`);
 * - the id ("For developers"): `renameNode` with every reference, the scenarios included;
 * - delete: the tab's own delete with reconnect.
 *
 * Typing into one node is one undo step (`panel:<node>` group); the panel edits from the latest
 * document, so two changes made in one gesture ("+ new step here", then the exit to it) compose.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import {
  useEditorCatalog,
  documentToCanvas,
  addNode,
  incomingOf,
  insertNodeBefore,
  nodePropertiesIn,
  type NewNode,
  outgoingOf,
  settingsKey,
  withNodeProperties,
  withOutgoing,
  hasNode,
} from "@/entities/flow"
import type { NodeProperties, Forms, OutgoingLabel } from "@/entities/flow"
import { useLatest } from "@/shared/hooks/use-latest"
import { canonical, type JsonObject } from "@/shared/lib/json"

import type { InlineActions } from "./editors/inline/actions"
import { targetOptions } from "./editors/inline/targets"
import type { EdgeTargetOption, IncomingView, NodePanelData } from "./editors/types"
import { useFieldChecks } from "./field-checks"
import type { FlowCommit, FlowHistory } from "./flow-history"
import { focusFirstField } from "./focus-field"
import { renameNode } from "./graph/rename"
import type { WorkingCopy } from "./graph/session"
import { heldProblems, shownProperties, type Held, type HeldProperties } from "./held-properties"
import { perKey } from "./per-key"
import type { DraftSession } from "./session"

interface TargetsOfInput {
  spec: JsonObject
  layout: JsonObject | null
  forms: Forms
  names: ReadonlyMap<string, string>
}

/** Every node as a target picker offers it, by name (`editors/inline/targets.ts`). */
export function targetsOf({ spec, layout, forms, names }: TargetsOfInput): EdgeTargetOption[] {
  const drawn = documentToCanvas({ spec, layout, forms }).nodes.map((n) => ({
    id: n.id,
    type: n.type,
    properties: n.data.properties,
  }))

  return targetOptions({ nodes: drawn, spec, nameOf: (id) => names.get(id) })
}

interface IncomingViewsInput {
  spec: JsonObject
  nodeId: string
  names: ReadonlyMap<string, string>
}

/** The ways into `nodeId` from other nodes, named (what deleting it asks about). */
export function incomingViews({ spec, nodeId, names }: IncomingViewsInput): IncomingView[] {
  const out: IncomingView[] = []

  for (const e of incomingOf(spec, nodeId))
    out.push({ ...e, sourceLabel: names.get(e.source) ?? "another step" })

  return out
}

/** What the flow canvas tab hands the node panel. */
export interface FlowPanelInput {
  graphId: string
  session: DraftSession
  forms: Forms
  names: ReadonlyMap<string, string>
  history: Pick<FlowHistory, "commit">
  /** Open a node on the canvas (`pan`: bring it into view), or close the panel. */
  open: (input: { stepId: string | null; pan: boolean }) => void
  /** Delete a node, its ways in sent to `reconnectTo` or left unconnected. */
  remove: (stepIds: readonly string[], reconnectTo: string | null) => void
}

/**
 * What the panel for one node shows (`ui/editors/flow-panel.tsx` draws it): why the editor
 * catalog could not load, that it is loading, or the node panel's data.
 */
export type FlowPanelView =
  | { status: "error"; error: unknown }
  | { status: "pending" }
  | { status: "ready"; panel: NodePanelData }

const NO_HELD: HeldProperties = new Map()

/**
 * The panel for one node, shown below the canvas's read-out (`FlowCanvas` `details`); null for a
 * step the document does not have.
 */
export function useFlowPanel(input: FlowPanelInput): (stepId: string) => FlowPanelView | null {
  const { graphId, session, forms, names, open, remove } = input
  const { commit } = input.history
  const editorCatalog = useEditorCatalog()
  const [held, setHeld] = useState<HeldProperties>(NO_HELD)

  // The latest working copy, ahead of the next render after a commit (edits in one gesture compose).
  const doc = useRef<WorkingCopy>(session.working)

  useEffect(() => {
    doc.current = session.working
  }, [session.working])
  const read = useCallback(() => doc.current.spec, [])
  const checks = useFieldChecks(read)

  const apply = useCallback(
    (next: FlowCommit, group?: string) => {
      doc.current = { ...doc.current, ...next }
      commit(next, group)
    },
    [commit],
  )

  // Fields that do not decode block a save, as on the old canvas; reported when they change.
  const { spec } = session.working
  const { update } = session
  const problems = useMemo(() => heldProblems(held, spec), [held, spec])
  const reported = useRef("[]")

  useEffect(() => {
    const key = canonical(problems)

    if (key === reported.current) return

    reported.current = key
    update({}, problems)
  }, [problems, update])

  // The latest names, read when a handler runs (so the handlers need not change with them).
  const namesNow = useLatest(names)

  // Every handler the panel gets for a node, made once per node: they read the
  // latest document when they run, so an editor sees the same functions on every render.
  const editsFor = useMemo(() => {
    const nameOf = (id: string) => namesNow.current.get(id)
    const onClose = () => open({ stepId: null, pan: false })

    return perKey((stepId: string) => {
      const group = `panel:${stepId}`
      const onProperties = (properties: NodeProperties) => {
        const now = doc.current
        const type = nodePropertiesIn({ copy: now, nodeId: stepId, forms })?.type ?? "UNKNOWN"
        const written = withNodeProperties({
          spec: now.spec,
          nodeId: stepId,
          properties,
          plan: forms[type] ?? [],
        })
        const entry: Held = {
          properties,
          key: settingsKey(written.spec, stepId),
          problems: written.problems,
        }

        setHeld((map) => new Map(map).set(stepId, entry))

        if (written.spec !== now.spec) apply({ spec: written.spec, layout: now.layout }, group)
      }
      const onEdges = (labels: OutgoingLabel[]) => {
        const now = doc.current

        apply(
          { spec: withOutgoing({ spec: now.spec, nodeId: stepId, labels }), layout: now.layout },
          group,
        )
      }
      const inline: InlineActions = {
        editSpec: (change) =>
          apply({ spec: change(doc.current.spec), layout: doc.current.layout }, group),
        createNode: ({ type, id, title, config }) => {
          const now = doc.current

          if (hasNode(now.spec, id)) return null

          const node: NewNode = { type, id }

          if (title) node.title = title

          if (config) node.config = config

          const made = addNode(now, node)

          apply(made.copy, group)

          return made.id
        },
        reveal: (id) => {
          open({ stepId: id, pan: true })
          focusFirstField(id)
        },
        insertBefore: ({ type, id, title }) => {
          const node: NewNode = { type, id }

          if (title) node.title = title

          const made = insertNodeBefore({ copy: doc.current, target: stepId, node })

          if (!made) return null

          apply(made.copy)
          // Open the new lookup: the author picks what it looks up next.
          open({ stepId: made.id, pan: true })

          return made.id
        },
      }
      const onRename = (to: string) => {
        const next = renameNode({ copy: doc.current, from: stepId, to })

        if (next === doc.current) return

        apply(next)
        open({ stepId: to, pan: false })
      }
      const onDelete = (reconnectTo: string | null) => {
        remove([stepId], reconnectTo)
        open({ stepId: null, pan: false })
      }

      return { onProperties, onEdges, inline, onRename, nameOf, onDelete, onClose }
    })
  }, [forms, apply, open, remove, namesNow])

  return useCallback(
    (stepId: string): FlowPanelView | null => {
      const working = session.working
      const node = nodePropertiesIn({ copy: working, nodeId: stepId, forms })

      if (!node) return null

      if (editorCatalog.status === "error") return { status: "error", error: editorCatalog.error }

      if (editorCatalog.status === "pending") return { status: "pending" }

      const edits = editsFor(stepId)
      const panel: NodePanelData = {
        graphId,
        spec: working.spec,
        catalog: editorCatalog.catalog,
        canvasId: stepId,
        documentId: stepId,
        type: node.type,
        properties: shownProperties({
          held,
          nodeId: stepId,
          spec: working.spec,
          fromDocument: node.properties,
        }),
        isNew: !hasNode(session.server.draft.spec, stepId),
        plan: forms[node.type] ?? [],
        labels: outgoingOf(working.spec, stepId),
        targets: targetsOf({ spec: working.spec, layout: working.layout, forms, names }),
        diagnostics: session.validation?.result.diagnostics ?? [],
        checkExpression: checks.checkExpression,
        checkTemplate: checks.checkTemplate,
        onProperties: edits.onProperties,
        onEdges: edits.onEdges,
        inline: edits.inline,
        onRename: edits.onRename,
        nameOf: edits.nameOf,
        incoming: incomingViews({ spec: working.spec, nodeId: stepId, names }),
        onDelete: edits.onDelete,
        onClose: edits.onClose,
      }

      return { status: "ready", panel }
    },
    [session, forms, editorCatalog, editsFor, graphId, held, checks, names],
  )
}
