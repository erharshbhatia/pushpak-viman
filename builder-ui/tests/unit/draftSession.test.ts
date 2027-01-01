/**
 * Draft lifecycle helpers: dirty state, diagnostics by node and field, import parsing,
 * and the text ⇄ value conversions every editor field uses (cleared fields return to what an
 * unset field is in the stored document; unchanged text never rewrites a value).
 */
import { describe, expect, it } from "vitest"

import {
  ctxSlots,
  dataScope,
  documentRefs,
  responseTemplate,
  tokenAt,
} from "@/entities/flow/model/data-scope"
import { celValue, cleared, textOf, textValue } from "@/entities/flow/model/field-values"
import { getAt, renameKey, setAt, yamlPathOf } from "@/entities/flow/model/json-path"
import { fieldInfo } from "@/entities/flow/model/schema-info"
import { isGraphId, parseGraphDocument, retarget } from "@/pages/draft/model/graph/import-document"
import {
  applyPatch,
  countBySeverity,
  diagnosticsUnder,
  formatPath,
  isDirty,
  nodeDiagnostics,
} from "@/pages/draft/model/graph/session"

import { editorCatalogFixture } from "./editorFixtures"
import { graphFixture } from "./fixtures"
import { objectAt } from "./support/json"

const d = (yaml_path: string, severity: "error" | "warning" = "error") => ({
  code: "V005",
  severity,
  message: "m",
  yaml_path,
})

describe("working copy", () => {
  const base = { spec: { nodes: { a: { type: "RESPOND" } } }, layout: null, scenarios: [] }

  it("is dirty when spec, layout or scenarios differ (key order ignored)", () => {
    expect(isDirty(base, { ...base, spec: { nodes: { a: { type: "RESPOND" } } } })).toBe(false)
    expect(isDirty(base, { ...base, spec: { nodes: { a: { type: "INFORM" } } } })).toBe(true)
    expect(isDirty(base, { ...base, layout: { nodes: {} } })).toBe(true)
    expect(isDirty(base, { ...base, scenarios: [{}] })).toBe(true)
  })

  it("a save from another tab keeps the canvas edits of the working copy", () => {
    const loaded = {
      spec: { graph: { title: "Old" }, nodes: { a: { type: "RESPOND" } }, params: { n: 1 } },
      scenarios: [],
    }
    // The canvas added a node (unsaved); Settings changed the title and removed params.
    const working = {
      spec: { ...loaded.spec, nodes: { a: { type: "RESPOND" }, b: { type: "INFORM" } } },
      layout: { x: 1 },
      scenarios: [],
    }
    const fromSettings = { spec: { graph: { title: "New" }, nodes: loaded.spec.nodes } }
    const merged = applyPatch({ working, loaded, patch: fromSettings })

    expect(merged.spec).toEqual({ graph: { title: "New" }, nodes: working.spec.nodes })
    expect(merged.layout).toEqual({ x: 1 })
    // Scenarios replace the working scenarios; the spec stays.
    const scenarios = applyPatch({ working, loaded, patch: { scenarios: [{ id: "s1" }] } })

    expect(scenarios.scenarios).toEqual([{ id: "s1" }])
    expect(scenarios.spec).toBe(working.spec)
  })

  it("maps diagnostics to the node and the field path inside it", () => {
    const all = [
      d("nodes.a.guard"),
      d("nodes.a.edges.next[0].when"),
      d("nodes.a"),
      d("nodes.b.tool"),
      d("context.x"),
    ]
    const byPath = nodeDiagnostics(all, "a")

    expect([...byPath.keys()]).toEqual(["guard", "edges.next[0].when", ""])
    expect(diagnosticsUnder(byPath, "edges")).toHaveLength(1)
    expect(diagnosticsUnder(byPath, "guard")).toHaveLength(1)
    expect(diagnosticsUnder(byPath, "gua")).toHaveLength(0)
    expect(countBySeverity([d("x"), d("y", "warning"), d("z")])).toEqual({ errors: 2, warnings: 1 })
    expect(formatPath(["calls", "health", "input", 0])).toBe("calls.health.input[0]")
    expect(yamlPathOf("n", ["edges", "next", 0, "when"])).toBe("nodes.n.edges.next[0].when")
  })
})

describe("import", () => {
  it("reads YAML and JSON documents and their graph id and kind", () => {
    const yaml = parseGraphDocument(
      "graph:\n  id: my_graph\n  kind: SUBGRAPH\nentry: done\nnodes:\n  done: {type: COMPLETE, outcome: DONE}\n",
    )

    expect(yaml).toMatchObject({ ok: true, graphId: "my_graph", kind: "SUBGRAPH" })
    const json = parseGraphDocument(
      JSON.stringify({ graph_id: "x", spec: { graph: { id: "x", kind: "ROOT" } } }),
    )

    expect(json).toMatchObject({ ok: true, graphId: "x", kind: "ROOT" })
  })

  it("refuses empty text, non-mappings, bad YAML and non-JSON values", () => {
    expect(parseGraphDocument("  ").ok).toBe(false)
    expect(parseGraphDocument("- a\n- b").ok).toBe(false)
    expect(parseGraphDocument("a: [1, 2").ok).toBe(false)
    expect(parseGraphDocument("a: 1\na: 2").ok).toBe(false)
  })

  it("a bad or missing id reads as null; retarget sets id and kind", () => {
    expect(parseGraphDocument("graph: {id: Bad-Id}\n")).toMatchObject({
      ok: true,
      graphId: null,
      kind: null,
    })
    expect(
      retarget({ document: { graph: { id: "a", title: "t" } }, graphId: "b", kind: "ROOT" }),
    ).toEqual({
      graph: { id: "b", title: "t", kind: "ROOT" },
    })
    expect(isGraphId("ok_1")).toBe(true)
    expect(isGraphId("1bad")).toBe(false)
  })
})

describe("field values", () => {
  it("a cleared field returns to null when stored as null, else is removed", () => {
    expect(cleared(null)).toBeNull()
    expect(cleared("x")).toBeUndefined()
    expect(textValue("", null)).toBeNull()
    expect(textValue("", "x")).toBeUndefined()
    expect(textValue("y", "x")).toBe("y")
  })

  it("CEL literals stay literals while they read as one", () => {
    expect(celValue("12", 12)).toBe(12)
    expect(celValue("true", false)).toBe(true)
    expect(celValue("params.n", 12)).toBe("params.n")
    expect(celValue("12", "x")).toBe("12")
    expect(celValue(textOf(3), 3)).toBe(3)
    expect(celValue("", null)).toBeNull()
  })
})

describe("json paths", () => {
  it("sets, removes and renames without touching other keys", () => {
    const doc = { a: { b: [1, { c: 2 }] }, z: null }

    expect(getAt(doc, ["a", "b", 1, "c"])).toBe(2)
    expect(setAt({ root: doc, path: ["a", "b", 1, "c"], value: 3 })).toEqual({
      a: { b: [1, { c: 3 }] },
      z: null,
    })
    expect(setAt({ root: doc, path: ["z"], value: undefined })).toEqual({ a: { b: [1, { c: 2 }] } })
    expect(setAt({ root: doc, path: ["n", "m"], value: "x" })).toEqual({ ...doc, n: { m: "x" } })
    expect(
      Object.keys(
        objectAt(
          renameKey({ root: { m: { a: 1, b: 2, c: 3 } }, path: ["m"], from: "b", to: "x" }).m,
          "m",
        ),
      ),
    ).toEqual(["a", "x", "c"])
  })
})

describe("data picker scope", () => {
  const spec = graphFixture("restart_instance").spec
  const catalog = editorCatalogFixture()

  it("lists ctx slots with the fields of their named types, params, built-ins and locals", () => {
    const scope = dataScope({ spec, namedTypes: catalog.types, locals: ["result"] })
    const paths = scope.map((s) => s.path)

    expect(paths).toContain("ctx.account")
    expect(paths.some((p) => p.startsWith("ctx.account."))).toBe(true)
    expect(paths).toContain("ctx.cooldown.blocked") // a local type's field
    expect(paths).toContain("params.max_rechecks")
    expect(paths).toContain("turn.text")
    expect(scope.find((s) => s.path === "result")?.origin).toBe("local")
    expect(ctxSlots(spec)).toContain("ctx.instances")
  })

  it("subgraph inputs are input.<name>; refs come from the document sections", () => {
    const sub = graphFixture("find_account").spec

    expect(dataScope({ spec: sub, namedTypes: catalog.types }).map((s) => s.path)).toContain(
      "input.purpose",
    )
    const refs = documentRefs(sub)

    expect(refs.outcomes).toEqual(["FOUND", "NOT_FOUND"])
    expect(refs.outputs).toEqual(["account", "checked"])
    expect(documentRefs(spec).policies).toEqual(["cooldown"])
    expect(responseTemplate(spec, "restarted")?.path).toBe("responses.restarted.text.en.default")
    expect(responseTemplate(spec, "nope")).toBeNull()
  })

  it("finds the token being typed", () => {
    expect(tokenAt("count(ctx.out", 13)).toEqual({ token: "ctx.out", start: 6 })
    expect(tokenAt("a + ", 4)).toEqual({ token: "", start: 4 })
  })
})

describe("field metadata from the node type schema", () => {
  const schemas = editorCatalogFixture().schemas

  it("required, defaults, enums, bounds, also inside maps and nested objects", () => {
    expect(fieldInfo(schemas.ACT, ["tool"]).required).toBe(true)
    expect(fieldInfo(schemas.ACT, ["requires_confirmation"]).default).toBe(false)
    expect(fieldInfo(schemas.COLLECT, ["slot", "extract"])).toMatchObject({
      default: "auto",
      options: ["auto", "pattern", "model", "none"],
    })
    expect(fieldInfo(schemas.COLLECT, ["accept"]).options).toEqual(["text", "attachment"])
    expect(fieldInfo(schemas.EXTRACT, ["min_confidence"])).toMatchObject({ minimum: 0, maximum: 1 })
    expect(fieldInfo(schemas.FETCH, ["calls", "any", "tool"]).required).toBe(true)
    expect(fieldInfo(schemas.FETCH, ["calls", "any", "optional"]).default).toBe(false)
    expect(fieldInfo(schemas.CHOOSE, ["extra_options", 0, "id"]).required).toBe(true)
    expect(fieldInfo(schemas.ACT, ["nope"])).toEqual({ required: false })
  })
})
