/**
 * Acceptance criterion 2 at the document layer: on every stored graph, each edit kind
 * the flow canvas makes (move, connect, reconnect, delete, add, stage edit, collapse) changes only
 * what it is for, measured with the engine's own checksums (`tests/e2e/support/checksum.ts`, the
 * `spec_checksum` / `candidate_checksum` formula, checked against the API in
 * `flow-roundtrip.spec.ts`). Moves, stage edits and collapse leave the spec and its checksum
 * unchanged; the others touch only their nodes. The e2e spec makes the same edits with real
 * gestures and saves them through the real draft API.
 */
import { describe, expect, it } from "vitest"

import {
  addNode,
  connectExit,
  deleteNodes,
  incomingOf,
  moveNodes,
  outgoingOf,
  retargetExits,
  type FlowCopy,
} from "@/entities/flow/model/flow-edits"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { buildModel } from "@/features/flow-canvas/model/flow-model"
import {
  mergeWithNextIn,
  moveToStageIn,
  renameStageIn,
  savedStages,
} from "@/features/flow-canvas/model/flow-stages"
import { collapseModel } from "@/features/flow-canvas/model/stage-frames"
import { defined } from "@/shared/lib/defined"
import { asObject } from "@/shared/lib/json"

import { changedPaths, pythonCanonical, specChecksum } from "../e2e/support/checksum"
import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, graphFixtures } from "./fixtures"

const editor = editorCatalogFixture()
const vocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: catalogFixture().subgraphs,
  eventSources: editor.eventSources,
})
const ALL = graphFixtures()
const nodeIds = (copy: FlowCopy) => Object.keys(asObject(copy.spec.nodes))
const only = (paths: string[], allowed: RegExp) => paths.filter((p) => !allowed.test(p))

describe("the checksum formula", () => {
  it('writes JSON as Python’s json.dumps(sort_keys=True, separators=(",", ":")) does', () => {
    expect(pythonCanonical({ b: 1, a: [true, null, "x"], c: { z: 1.5, y: "é—" } })).toBe(
      '{"a":[true,null,"x"],"b":1,"c":{"y":"\\u00e9\\u2014","z":1.5}}',
    )
  })
})

describe.each(ALL.map((g) => [g.graph_id, g] as const))(
  "%s: each edit changes only what it is for",
  (_, g) => {
    const start: FlowCopy = { spec: g.spec, layout: g.layout }
    const before = specChecksum(g.spec)
    const ids = nodeIds(start)
    const withExit = defined(
      ids.find((id) => outgoingOf(g.spec, id).length > 0),
      "step with an exit",
    )
    const other = defined(
      ids.find(
        (id) =>
          id !== withExit &&
          !outgoingOf(g.spec, withExit).some((l) => l.targets.some((t) => t.to === id)),
      ),
      `step not linked from ${withExit}`,
    )

    it("move: only layout.nodes.<id>.flow; the checksum unchanged", () => {
      const moved = moveNodes(start, new Map([[defined(ids[0], "first id"), { x: 120, y: 40 }]]))

      expect(specChecksum(moved.spec)).toBe(before)
      expect(changedPaths(g.spec, moved.spec)).toEqual([])
      expect(
        only(
          changedPaths(start.layout, moved.layout),
          /^(nodes\.[^.]+(\.flow)?|format|direction|nodes|\(root\))$/,
        ),
      ).toEqual([])
    })

    it("stage edits: only layout.stages; the checksum unchanged", () => {
      const stages = buildModel({
        spec: g.spec,
        vocabulary,
        options: {
          showAll: false,
          rows: "stages",
          saved: null,
        },
      }).flowStages
      let next = renameStageIn({
        copy: start,
        shown: stages,
        stageId: defined(stages[0], "first stage").id,
        title: "Renamed",
      })

      if (stages.length > 1) {
        next = moveToStageIn({
          copy: next,
          shown: defined(savedStages(next.layout), "saved stages"),
          stepIds: [
            defined(defined(stages[1], "second stage").nodes[0], "first step of the second stage"),
          ],
          stageId: defined(stages[0], "first stage").id,
        })
        next = mergeWithNextIn({
          copy: next,
          shown: defined(savedStages(next.layout), "saved stages"),
          stageId: defined(stages[0], "first stage").id,
        })
      }

      expect(specChecksum(next.spec)).toBe(before)
      expect(
        only(changedPaths(start.layout, next.layout), /^(stages|format|direction|nodes|\(root\))$/),
      ).toEqual([])
    })

    it("collapse: a view; nothing in the document changes", () => {
      const model = buildModel({
        spec: g.spec,
        vocabulary,
        options: { showAll: false, rows: "stages", saved: null },
      })
      const collapsed = collapseModel(model, new Set(model.flowStages.map((s) => s.id)))

      expect(collapsed).toBeDefined()
      expect(specChecksum(g.spec)).toBe(before)
      expect(pythonCanonical(start.layout)).toBe(pythonCanonical(g.layout))
    })

    it("connect and reconnect: only the source node’s exits", () => {
      const label = defined(outgoingOf(g.spec, withExit)[0], "first exit").label
      const connected = connectExit({ spec: g.spec, source: withExit, label, target: other })

      expect(
        only(changedPaths(g.spec, connected), new RegExp(`^nodes\\.${withExit}\\.edges`)),
      ).toEqual([])
      const retargeted = retargetExits({
        spec: g.spec,
        source: withExit,
        edgeIds: [`${withExit}--${label}--0`],
        to: other,
      })

      expect(changedPaths(g.spec, retargeted).length).toBeGreaterThan(0)
      expect(
        only(changedPaths(g.spec, retargeted), new RegExp(`^nodes\\.${withExit}\\.edges`)),
      ).toEqual([])
    })

    it("delete: the node, the nodes that led to it, the start only if it was the start", () => {
      const victim = defined(ids[ids.length - 1], "last step")
      const sources = incomingOf(g.spec, victim).map((e) => e.source)
      const done = deleteNodes({ copy: start, ids: [victim] })
      const allowed = [victim, ...sources].map((id) => `nodes\\.${id}(\\.|$)`).join("|")
      const extra = g.spec.entry === victim ? "|entry" : ""

      expect(
        only(changedPaths(g.spec, done.copy.spec), new RegExp(`^(${allowed}${extra})`)),
      ).toEqual([])
      expect(changedPaths(g.spec, done.copy.spec)).toContain(`nodes.${victim}`)
    })

    it("add: only the new node", () => {
      const added = addNode(start, { type: "INFORM", at: { x: 0, y: 0 } })

      expect(changedPaths(g.spec, added.copy.spec)).toEqual([`nodes.${added.id}`])
    })
  },
)
