/**
 * The spec reader (`entities/flow/model/spec.ts`) on every real graph: the engine's own graphs
 * (`tests/fixtures/engine/graphs/<id>/graph.yaml`) and the committed fixtures. Every edge value the
 * engine accepts reads as a target, and reading leaves the JSON byte-identical.
 */
import { readdirSync, readFileSync } from "node:fs"

import { describe, expect, it } from "vitest"
import YAML from "yaml"

import { formsOf } from "@/entities/flow/model/catalog"
import { documentToCanvas } from "@/entities/flow/model/document"
import { edgeTarget, exitsOf, targetsOf } from "@/entities/flow/model/spec"
import { asObject, isJsonValue, type JsonObject } from "@/shared/lib/json"

import { catalogFixture, engineGraphsDir, graphFixtures } from "./fixtures"

const forms = formsOf(catalogFixture())

function engineGraph(id: string): JsonObject {
  const value: unknown = YAML.parse(readFileSync(`${engineGraphsDir}${id}/graph.yaml`, "utf8"))

  if (!isJsonValue(value) || typeof value !== "object" || value === null || Array.isArray(value))
    throw new Error(`${id}/graph.yaml is not a JSON object`)

  return value
}

const GRAPHS: [string, JsonObject][] = [
  ...readdirSync(engineGraphsDir)
    .toSorted()
    .map((id): [string, JsonObject] => [`engine ${id}`, engineGraph(id)]),
  ...graphFixtures().map((g): [string, JsonObject] => [`fixture ${g.graph_id}`, g.spec]),
]

describe("edge targets", () => {
  it("reads a plain target, a guarded list and skips what is no target", () => {
    const exits = exitsOf({
      next: "b",
      done: [{ when: "x > 1", to: "c", note: "kept" }, { to: "d" }],
      odd: 3,
    })

    expect(exits).toEqual([
      { label: "next", target: { form: "single", to: "b" } },
      {
        label: "done",
        target: {
          form: "list",
          entries: [
            { when: "x > 1", to: "c", stored: { when: "x > 1", to: "c", note: "kept" } },
            { when: null, to: "d", stored: { to: "d" } },
          ],
        },
      },
    ])
    expect(exits.flatMap((exit) => targetsOf(exit.target))).toEqual(["b", "c", "d"])
    expect(edgeTarget(null)).toBeNull()
  })
})

describe.each(GRAPHS)("%s", (_, spec) => {
  const text = JSON.stringify(spec)
  const nodes = Object.entries(asObject(spec.nodes))

  it("has nodes", () => {
    expect(nodes.length).toBeGreaterThan(0)
  })

  it("reads every stored edge value as a target the engine accepts", () => {
    for (const [, raw] of nodes) {
      const edges = asObject(asObject(raw).edges)

      for (const value of Object.values(edges)) {
        const target = edgeTarget(value)

        expect(target).not.toBeNull()

        if (target?.form !== "list") continue

        // Every entry names a node; every guard but the last is text, the last is the fallback.
        target.entries.forEach((entry, index) => {
          expect(entry.to).not.toBe("")
          expect(entry.when === null).toBe(index === target.entries.length - 1)
        })
      }

      expect(exitsOf(edges)).toHaveLength(Object.keys(edges).length)
    }
  })

  it("reading, and drawing it on the canvas, leave the JSON byte-identical", () => {
    for (const [, raw] of nodes) exitsOf(asObject(raw).edges)

    documentToCanvas({ spec, layout: null, forms })

    expect(JSON.stringify(spec)).toBe(text)
  })
})
