/**
 * Edge conditions: a node's outgoing edges as labels and guarded branches, edited and
 * written back to canvas edges so a save stores exactly that (`when: null` else entries and
 * other entry keys kept), with canvas edge labels kept in sync.
 */
import { describe, expect, it } from "vitest"

import {
  addElse,
  branchProblems,
  removeBranch,
  simplify,
  type OutgoingLabel,
} from "@/entities/flow/model/outgoing"
import { labelOptions } from "@/pages/draft/model/editors/edges/labels"
import { NODE_EDITORS } from "@/pages/draft/ui/editors/registry"
import { defined } from "@/shared/lib/defined"

import { editorCatalogFixture } from "./editorFixtures"

describe("guarded branches", () => {
  it("else branch: added at the end, and a lone else becomes a plain edge again", () => {
    let labels: OutgoingLabel[] = [
      { label: "next", form: "list", targets: [{ to: "a", when: "x" }] },
    ]

    labels = addElse({ labels, label: "next", to: "b" })
    expect(defined(labels[0], "first label").targets.at(-1)).toEqual({ to: "b" })
    labels = removeBranch({ labels, label: "next", index: 0 })
    labels = simplify(labels, "next")
    expect(labels).toEqual([{ label: "next", form: "single", targets: [{ to: "b" }] }])
  })

  it("flags a list without else, branches after the else, and empty conditions", () => {
    const problems = branchProblems([
      { label: "next", form: "list", targets: [{ to: "a", when: "x" }] },
      { label: "yes", form: "list", targets: [{ to: "a" }, { to: "b", when: "y" }] },
      { label: "no", form: "list", targets: [{ to: "a", when: " " }, { to: "b" }] },
    ])

    expect(problems.map((p) => [p.label, p.index])).toEqual([
      ["next", null],
      ["yes", 1],
      ["no", 0],
    ])
  })
})

describe("edge labels a node may take", () => {
  const catalog = editorCatalogFixture()

  it("catalog labels, required first; skip is required while a guard is set", () => {
    const options = labelOptions({
      type: "CONFIRM",
      config: { guard: "has(ctx.x)" },
      usedLabels: [],
      nodeTypes: catalog.nodeTypes,
      subgraphs: catalog.subgraphs,
      definition: NODE_EDITORS.CONFIRM,
    })

    expect(options.flatMap((o) => (o.required ? [o.label] : [])).toSorted()).toEqual([
      "no",
      "skip",
      "yes",
    ])
    const without = labelOptions({
      type: "CONFIRM",
      config: {},
      usedLabels: [],
      nodeTypes: catalog.nodeTypes,
      subgraphs: catalog.subgraphs,
      definition: NODE_EDITORS.CONFIRM,
    })

    expect(without.find((o) => o.label === "skip")?.required).toBe(false)
  })

  it("a SUBGRAPH node takes its pinned subgraph’s outcomes", () => {
    const options = labelOptions({
      type: "SUBGRAPH",
      config: { graph: "find_account@1" },
      usedLabels: [],
      nodeTypes: catalog.nodeTypes,
      subgraphs: catalog.subgraphs,
      definition: NODE_EDITORS.SUBGRAPH,
    })

    expect(options.filter((o) => o.required).map((o) => o.label)).toEqual(["FOUND", "NOT_FOUND"])
  })

  it("CHOOSE extra options and WAIT_EVENT hints add their labels", () => {
    const choose = labelOptions({
      type: "CHOOSE",
      config: { extra_options: [{ id: "none", label: "x" }] },
      usedLabels: [],
      nodeTypes: catalog.nodeTypes,
      subgraphs: catalog.subgraphs,
      definition: NODE_EDITORS.CHOOSE,
    })

    expect(choose.map((o) => o.label)).toContain("option.none")
    const wait = labelOptions({
      type: "WAIT_EVENT",
      config: { hints: ["rack_monitor"] },
      usedLabels: [],
      nodeTypes: catalog.nodeTypes,
      subgraphs: catalog.subgraphs,
      definition: NODE_EDITORS.WAIT_EVENT,
    })

    expect(wait.map((o) => o.label)).toContain("hint.rack_monitor")
  })
})
