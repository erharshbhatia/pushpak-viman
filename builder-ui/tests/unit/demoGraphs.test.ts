/**
 * The repo's demo graphs in the builder: every step opens and saves back unchanged, the outline
 * reaches the steps, and the layout draws no box on another. The graphs are edited on their own,
 * so nothing here names one of their steps.
 */
import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import { nodeConfigOf, nodePropertiesOf } from "@/entities/flow/model/document"
import { specNodes } from "@/entities/flow/model/spec"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { arrange } from "@/features/flow-canvas/model/arrange"
import { outlineOf } from "@/features/flow-canvas/model/outline"
import { asObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, demoGraphs } from "./fixtures"

const catalog = catalogFixture()
const forms = formsOf(catalog)
const vocabulary = vocabularyFrom({ ...editorCatalogFixture(), subgraphs: catalog.subgraphs })
const graphs = demoGraphs().map((g) => [g.graph_id, g.spec] as const)

describe.each(graphs)("demo graph %s", (_id, spec) => {
  it("opens and saves every step unchanged", () => {
    const nodes = specNodes(spec)

    expect(nodes.length).toBeGreaterThan(0)

    for (const { id, stored } of nodes) {
      const plan = (typeof stored.type === "string" ? forms[stored.type] : null) ?? []
      const read = nodeConfigOf(nodePropertiesOf({ id, config: stored, plan }), plan)
      const { type: _type, edges: _edges, ...config } = asObject(stored)

      expect(read.problems, id).toEqual([])
      expect(read.config, id).toEqual(config)
    }
  })

  it("reads as an outline", () => {
    expect(outlineOf(spec, vocabulary).lines.length).toBeGreaterThan(0)
  })

  it("is drawn without overlaps", async () => {
    const drawn = await arrange({
      spec,
      vocabulary,
      options: { showAll: false, rows: "auto", canvas: { width: 1300, height: 890 } },
    })

    expect(drawn.metrics.overlaps).toBe(0)
  }, 30_000)
})
