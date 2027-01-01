import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it } from "vitest"

import { CoverageSummary } from "@/pages/draft/ui/tests/CoverageBar"

const spec = {
  nodes: {
    identify: { type: "SUBGRAPH", graph: "find_account@1" },
    done: { type: "COMPLETE" },
  },
}

describe("nested coverage focus links", () => {
  it("focuses the enclosing root card, not a frame path", () => {
    const html = renderToStaticMarkup(
      createElement(
        MemoryRouter,
        null,
        createElement(CoverageSummary, {
          graphId: "g",
          spec,
          coverage: {
            total_edges: 1,
            covered_edges: 0,
            total_nodes: 2,
            covered_nodes: 0,
            uncovered_edges: ["find_account/ask->find_account/end:yes"],
            uncovered_nodes: [],
          },
        }),
      ),
    )

    expect(html).toContain('?focus=identify"')
    expect(html).not.toContain("?focus=find_account")
  })
})
