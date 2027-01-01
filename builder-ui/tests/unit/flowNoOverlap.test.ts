/**
 * No two drawn boxes overlap, on the biggest stored graph with the catalog's words, at several canvas sizes (the room changes the rows the layout picks).
 */
import { readFileSync } from "node:fs"

import { describe, expect, it } from "vitest"

import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { arrange } from "@/features/flow-canvas/model/arrange"
import type { Placed } from "@/features/flow-canvas/model/layout"
import { defined } from "@/shared/lib/defined"
import { parseJson } from "@/shared/lib/json"

import { catalogFixture, graphFixture } from "./fixtures"
import { liveCatalogAt } from "./support/catalog-readers"

const live = liveCatalogAt(
  parseJson(readFileSync(new URL("../fixtures/editor-catalog.json", import.meta.url), "utf8")),
)
const vocabulary = vocabularyFrom({ ...live, subgraphs: catalogFixture().subgraphs })

const apart = (a: Placed, b: Placed) =>
  a.x >= b.x + b.w || b.x >= a.x + a.w || a.y >= b.y + b.h || b.y >= a.y + a.h

describe("the flow layout draws no box on another", () => {
  const sizes = [
    { width: 700, height: 500 },
    { width: 1100, height: 700 },
    { width: 1300, height: 890 },
    { width: 1600, height: 892 },
  ]

  it.each(sizes)(
    "restart_instance in %o",
    async (canvas) => {
      const a = await arrange({
        spec: graphFixture("restart_instance").spec,
        vocabulary,
        options: {
          showAll: false,
          rows: "auto",
          canvas,
        },
      })
      const placed = [...a.laid.nodes.values()]
      const clashes: string[] = []

      for (let i = 0; i < placed.length; i++)
        for (let j = i + 1; j < placed.length; j++)
          if (!apart(defined(placed[i], `placed ${i}`), defined(placed[j], `placed ${j}`)))
            clashes.push(
              `${defined(placed[i], `placed ${i}`).node.id} × ${defined(placed[j], `placed ${j}`).node.id}`,
            )

      expect(clashes).toEqual([])
      expect(a.metrics.overlaps).toBe(0)
      // A full ELK run takes about a second here; with the whole suite running in parallel on a
      // busy machine it passes the 5 s default, so the layout gets room to finish.
    },
    30_000,
  )
})
