/**
 * Inline create and safe editing, pure parts: type expressions ⇄ the type builder,
 * node rename with refactor (every node of every stored graph), delete with reconnect, slot
 * type inference against the stored graphs' own declarations, response naming, template
 * field completion, and the subgraph helpers.
 */
import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import { documentToCanvas } from "@/entities/flow/model/document"
import {
  autoMapInputs,
  inferSlot,
  newResponseId,
  pascalCase,
  uncopiedInputs,
  withInputCopied,
  withOutputSlots,
  withResponse,
  withSlot,
} from "@/pages/draft/model/editors/inline/model"
import { nodeSummary, targetOptions } from "@/pages/draft/model/editors/inline/targets"
import { groupTargets } from "@/pages/draft/model/editors/inline/targets"
import { nodeIdProblem, renameInSpec, renameNode } from "@/pages/draft/model/graph/rename"
import {
  templateCompletions,
  templatePaths,
} from "@/pages/draft/model/settings/template-completions"
import { listItemType, parseTypeExpr, printTypeExpr } from "@/pages/draft/model/types/type-expr"
import { defined } from "@/shared/lib/defined"
import { asObject, canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, graphFixture, graphFixtures } from "./fixtures"
import { textAt } from "./support/json"

const forms = formsOf(catalogFixture())
const catalog = editorCatalogFixture()

/** Every type expression a stored graph declares (context, types, interface, policy outputs). */
function declaredTypes(spec: JsonObject): string[] {
  const out: string[] = []
  const specs = (map: JsonValue | undefined) =>
    Object.values(asObject(map)).forEach((f) => {
      const type = asObject(f).type

      if (typeof type === "string") out.push(type)
    })

  specs(spec.context)

  for (const t of Object.values(asObject(spec.types))) specs(asObject(t).fields)

  specs(asObject(spec.interface).inputs)
  specs(asObject(spec.interface).outputs)

  for (const p of Object.values(asObject(spec.policies))) specs(asObject(p).output)

  return out
}

describe("type builder: parse and print", () => {
  it.each([
    ["string", { base: "string", list: false, enumValues: [] }],
    ["list<acme.Order>", { base: "acme.Order", list: true, enumValues: [] }],
    ["enum[A, B_2]", { base: "enum", list: false, enumValues: ["A", "B_2"] }],
    ["list<enum[X, Y]>", { base: "enum", list: true, enumValues: ["X", "Y"] }],
    ["local.Thing", { base: "local.Thing", list: false, enumValues: [] }],
    ["", { base: "", list: false, enumValues: [] }],
  ])("%s", (text, model) => {
    expect(parseTypeExpr(text)).toEqual(model)
    expect(printTypeExpr(model)).toBe(text)
  })

  it("shapes it cannot show parse to null (edited as text)", () => {
    expect(parseTypeExpr("map<string, int>")).toBeNull()
    expect(parseTypeExpr("list<list<int>>")).toBeNull()
    expect(parseTypeExpr("enum[a b]")).toBeNull()
    expect(parseTypeExpr("Nope")).toBeNull()
  })

  it("every type declared in the stored graphs round-trips through the builder", () => {
    const all = graphFixtures().flatMap((f) => declaredTypes(f.spec))

    expect(all.length).toBeGreaterThan(50)

    for (const text of all) {
      const model = defined(parseTypeExpr(text), `type model of ${text}`)

      expect(printTypeExpr(model)).toBe(text)
    }
  })

  it("listItemType", () => {
    expect(listItemType("list<acme.Rack>")).toBe("acme.Rack")
    expect(listItemType("acme.Rack")).toBeNull()
  })
})

describe("node rename with refactor", () => {
  it("checks the id pattern and uniqueness", () => {
    expect(nodeIdProblem({ id: "Bad", taken: [] })).toMatch(/lowercase/)
    expect(nodeIdProblem({ id: "taken", taken: ["taken"] })).toMatch(/already exists/)
    expect(nodeIdProblem({ id: "mine", taken: ["mine"], current: "mine" })).toBeNull()
    expect(nodeIdProblem({ id: "fresh_1", taken: ["taken"] })).toBeNull()
  })

  it("restart_instance: entry, prompt expiry, guarded lists and layout follow", () => {
    const fixture = graphFixture("restart_instance")
    const layout = { format: "workflowbuilder-sdk/1", nodes: { find_customer: { x: 1, y: 2 } } }
    const spec = renameInSpec({ spec: fixture.spec, from: "find_customer", to: "who_is_it" })

    expect(spec.entry).toBe("who_is_it")
    const expired = renameInSpec({ spec: fixture.spec, from: "expired_close", to: "expired_end" })

    expect(asObject(expired.defaults).on_prompt_expired).toBe("expired_end")
    // A guarded list target (how_many.next → choose_instance as the else branch).
    const guarded = renameInSpec({
      spec: {
        nodes: {
          a: { type: "BRANCH", edges: { next: [{ when: "x", to: "b" }, { to: "c" }] } },
          b: { type: "COMPLETE" },
          c: { type: "COMPLETE" },
        },
      },
      from: "c",
      to: "z",
    })

    expect(asObject(asObject(guarded.nodes).a).edges).toEqual({
      next: [{ when: "x", to: "b" }, { to: "z" }],
    })
    const moved = renameNode({
      copy: { spec: fixture.spec, layout, scenarios: [] },
      from: "find_customer",
      to: "who_is_it",
    })

    expect(asObject(moved.layout?.nodes)).toEqual({ who_is_it: { x: 1, y: 2 } })
  })

  it("switch cases (edge labels) keep their labels and change their targets", () => {
    const spec = renameInSpec({
      spec: {
        nodes: {
          s: { type: "BRANCH", switch: "ctx.k", edges: { A: "t", default: "t" } },
          t: { type: "COMPLETE" },
        },
      },
      from: "t",
      to: "u",
    })

    expect(asObject(asObject(spec.nodes).s).edges).toEqual({ A: "u", default: "u" })
  })

  it("scenario cursors, visited and visit_count follow; frame paths and other roots stay", () => {
    const scenarios: JsonValue[] = [
      {
        id: "S1",
        script: [
          { user: "hi" },
          { expect: { cursor: "ask" } },
          { expect: { cursor: "sub/ask" } },
          { expect: { root: "other", cursor: "ask", status: "AWAITING_INPUT" } },
          { expect: { visited: ["ask", "done"], visit_count: { ask: 2 } } },
        ],
        assert: { visited: ["ask"], visit_count: { ask: 1, done: 1 } },
      },
    ]
    const spec = {
      entry: "ask",
      nodes: { ask: { type: "COLLECT", edges: { next: "done" } }, done: { type: "COMPLETE" } },
    }
    const out = renameNode({
      copy: { spec, layout: null, scenarios },
      from: "ask",
      to: "ask_amount",
    })

    expect(out.scenarios[0]).toEqual({
      id: "S1",
      script: [
        { user: "hi" },
        { expect: { cursor: "ask_amount" } },
        { expect: { cursor: "sub/ask" } },
        { expect: { root: "other", cursor: "ask", status: "AWAITING_INPUT" } },
        { expect: { visited: ["ask_amount", "done"], visit_count: { ask_amount: 2 } } },
      ],
      assert: { visited: ["ask_amount"], visit_count: { ask_amount: 1, done: 1 } },
    })
    expect(out.spec.entry).toBe("ask_amount")
  })

  it("an unknown or unchanged id leaves the copy as it is", () => {
    const copy = { spec: graphFixture("handoff").spec, layout: null, scenarios: [] }

    expect(renameNode({ copy, from: "nope", to: "x" })).toBe(copy)
    expect(renameNode({ copy, from: "x", to: "x" })).toBe(copy)
  })
})

describe("slot inference", () => {
  /** save_as targets of stored nodes whose type the node itself determines. */
  const cases = graphFixtures().flatMap((f) =>
    Object.entries(asObject(f.spec.nodes)).flatMap(([id, raw]) => {
      const node = asObject(raw)
      const context = asObject(f.spec.context)
      const out: {
        name: string
        node: JsonObject
        scope: JsonObject
        slot: string
        spec: JsonObject
      }[] = []
      const add = (scope: JsonObject) => {
        const slot =
          typeof scope.save_as === "string"
            ? /^ctx\.([a-z_]\w*)$/.exec(scope.save_as)?.[1]
            : undefined

        if (slot && slot in context)
          out.push({ name: `${f.graph_id}.${id}`, node, scope, slot, spec: f.spec })
      }

      if (typeof node.type === "string" && ["ACT", "EXTRACT", "COLLECT"].includes(node.type))
        add(node)

      if (node.type === "FETCH")
        Object.values(asObject(node.calls)).forEach((c) => add(asObject(c)))

      return out
    }),
  )

  it("agrees with the stored graphs for tool outputs, EXTRACT schemas and COLLECT slots", () => {
    let inferred = 0

    for (const c of cases) {
      const proposal = inferSlot(c.slot, {
        nodeType: textAt(c.node.type, `${c.name}.type`),
        config: c.node,
        scope: c.scope,
        spec: c.spec,
        catalog,
      })

      // A tool with no declared output (an engine built-in) gives no type: nothing to compare.
      if (proposal.from === null) continue

      inferred++
      expect(proposal.type, c.name).toBe(asObject(asObject(c.spec.context)[c.slot]).type)
    }

    expect(inferred).toBeGreaterThan(10)
  })

  it("sets the source from the node kind", () => {
    const base = { config: {}, scope: {}, spec: {}, catalog }

    expect(inferSlot("x", { ...base, nodeType: "ACT" }).source).toBe("ENTERPRISE")
    expect(inferSlot("x", { ...base, nodeType: "FETCH" }).source).toBe("ENTERPRISE")
    expect(inferSlot("x", { ...base, nodeType: "COLLECT" }).source).toBe("CUSTOMER")
    expect(inferSlot("x", { ...base, nodeType: "CHOOSE" }).source).toBe("CUSTOMER")
    expect(inferSlot("x", { ...base, nodeType: "CONFIRM" }).source).toBe("CUSTOMER")
    expect(inferSlot("x", { ...base, nodeType: "EXTRACT" }).source).toBe("MODEL")
    expect(inferSlot("x", { ...base, nodeType: "AGENT" }).source).toBe("MODEL")
    expect(inferSlot("x", { ...base, nodeType: "SET" }).source).toBe("COMPUTED")
    expect(inferSlot("x", { ...base, nodeType: "DECIDE" }).source).toBe("COMPUTED")
  })

  it("a subgraph saved into one slot gets a local type of its outputs", () => {
    const sub = defined(
      catalog.subgraphs.find((s) => s.outputs.length > 0),
      "catalog subgraph with outputs",
    )
    const proposal = inferSlot("result", {
      nodeType: "SUBGRAPH",
      config: { graph: sub.ref },
      scope: { graph: sub.ref },
      spec: {},
      catalog,
    })

    expect(proposal.type).toBe("local.Result")
    expect(Object.keys(asObject(asObject(proposal.newTypes.Result).fields))).toEqual(
      sub.outputs.map((o) => o.name),
    )
    const spec = withSlot({}, proposal)

    expect(asObject(spec.context).result).toEqual({
      type: "local.Result",
      source: "COMPUTED",
      freshness: null,
      pii: false,
    })
    // The same fields again reuse the type.
    const again = inferSlot("other", {
      nodeType: "SUBGRAPH",
      config: { graph: sub.ref },
      scope: {},
      spec,
      catalog,
    })

    expect(again.type).toBe("local.Result")
    expect(again.newTypes).toEqual({})
  })

  it("DECIDE takes the policy outputs; CHOOSE its item or choices; SET its value", () => {
    const fixture = graphFixture("open_ticket")
    const decide = inferSlot("mapping", {
      nodeType: "DECIDE",
      config: { policy: "sorting" },
      scope: {},
      spec: { ...fixture.spec, types: {} },
      catalog,
    })

    expect(decide.type).toBe("local.Mapping")
    const choose = inferSlot("pick", {
      nodeType: "CHOOSE",
      config: { choices: ["A", "B"] },
      scope: {},
      spec: {},
      catalog,
    })

    expect(choose.type).toBe("enum[A, B]")
    const spec = { context: { items: { type: "list<acme.Item>" } } }
    const fromData = inferSlot("pick", {
      nodeType: "CHOOSE",
      config: { options: "ctx.items" },
      scope: {},
      spec,
      catalog,
    })

    expect(fromData.type).toBe("acme.Item")
    const set = (value: JsonValue) =>
      inferSlot("v", { nodeType: "SET", config: {}, scope: {}, value, spec, catalog }).type

    expect(set("'TEXT'")).toBe("string")
    expect(set("3")).toBe("int")
    expect(set(true)).toBe("bool")
    expect(set("ctx.items")).toBe("list<acme.Item>")
    expect(set("f(x)")).toBe("string")
  })

  it("pascalCase", () => {
    expect(pascalCase("order_status")).toBe("OrderStatus")
  })
})

describe("inline message", () => {
  it("names the response after the node, unique", () => {
    expect(newResponseId({ nodeId: "thanks", path: ["message"], taken: [] })).toBe("thanks")
    expect(newResponseId({ nodeId: "ask_amount", path: ["prompt"], taken: [] })).toBe(
      "ask_amount_prompt",
    )
    expect(
      newResponseId({ nodeId: "ask_amount", path: ["prompt"], taken: ["ask_amount_prompt"] }),
    ).toBe("ask_amount_prompt_2")
    expect(newResponseId({ nodeId: "pick", path: ["extra_options", 0, "label"], taken: [] })).toBe(
      "pick_label",
    )
  })

  it("adds a template response", () => {
    const spec = withResponse({ spec: { responses: { a: { mode: "TEMPLATE" } } }, id: "b" })

    expect(Object.keys(asObject(spec.responses))).toEqual(["a", "b"])
    expect(asObject(asObject(spec.responses).b).text).toEqual({ en: { default: "" } })
  })
})

describe("template field completion", () => {
  const spec = {
    context: { order: { type: "local.Order" }, status: { type: "acme.Status" } },
    types: { Order: { fields: { id: { type: "string" }, total: { type: "decimal" } } } },
  }
  const named = [
    {
      name: "acme.Status",
      fields: [
        { name: "state", type: "string" },
        { name: "next_action", type: "string" },
      ],
    },
  ]
  const scope = {
    filters: ["upper"],
    ctx: ["order", "status"],
    params: [],
    paths: templatePaths(spec, named),
  }
  const at = (text: string) =>
    templateCompletions({ text, caret: text.length, scope }).map((c) => c.insert)

  it("lists the fields of a typed slot (local and catalog types)", () => {
    expect(at("{{ ctx.order.")).toEqual(["id", "total"])
    expect(at("{{ ctx.status.n")).toEqual(["next_action"])
    expect(at("{{ ctx.o")).toEqual(["order"])
  })

  it("stored catalog types complete too", () => {
    const fixture = graphFixture("diagnose_gpu_issue")
    const paths = templatePaths(fixture.spec, catalog.types)
    const typed = paths.filter((p) => p.split(".").length === 3)

    expect(typed.length).toBeGreaterThan(5)
  })
})

describe("subgraph helpers", () => {
  it("auto-maps inputs to same-named slots, keeping set ones", () => {
    const spec = { context: { account: {}, concern: {} } }
    const out = autoMapInputs({
      input: { concern: "ctx.other" },
      inputs: [{ name: "account" }, { name: "concern" }, { name: "x" }],
      spec,
    })

    expect(out).toEqual({ concern: "ctx.other", account: "ctx.account" })
  })

  it("creates a slot per missing output", () => {
    const spec = withOutputSlots({ context: { a: { type: "int" } } }, [
      { name: "a", type: "int" },
      { name: "b", type: "string" },
    ])

    expect(Object.keys(asObject(spec.context))).toEqual(["a", "b"])
  })

  it("copies an interface input into context through the start SET", () => {
    const spec: JsonObject = {
      entry: "start",
      interface: { inputs: { amount: { type: "decimal" } } },
      nodes: { start: { type: "RESPOND", edges: { next: "done" } }, done: { type: "COMPLETE" } },
    }

    expect(uncopiedInputs(spec)).toEqual(["amount"])
    const once = withInputCopied(spec, "amount")

    expect(once.entry).toBe("copy_inputs")
    expect(asObject(once.nodes).copy_inputs).toMatchObject({
      type: "SET",
      set: { "ctx.amount": "input.amount" },
      edges: { next: "start" },
    })
    expect(asObject(once.context).amount).toMatchObject({ type: "decimal" })
    // A second input goes into the same SET.
    const twice = withInputCopied(
      { ...once, interface: { inputs: { amount: { type: "decimal" }, who: { type: "string" } } } },
      "who",
    )

    expect(asObject(asObject(twice.nodes).copy_inputs).set).toEqual({
      "ctx.amount": "input.amount",
      "ctx.who": "input.who",
    })
    expect(Object.keys(asObject(twice.nodes))).toHaveLength(3)
  })
})

describe("edge target picker", () => {
  const fixture = graphFixture("restart_instance")
  const canvas = documentToCanvas({ spec: fixture.spec, layout: fixture.layout, forms })
  const options = targetOptions({
    nodes: canvas.nodes.map((n) => ({
      id: n.id,
      type: n.data.type,
      properties: n.data.properties,
    })),
    spec: fixture.spec,
  })

  it("describes nodes by description or first message", () => {
    const described = options.filter((o) => o.description)

    expect(described.length).toBeGreaterThan(options.length / 3)
    const respond = canvas.nodes.find(
      (n) => n.data.type === "RESPOND" && !n.data.properties.description,
    )

    if (respond) expect(nodeSummary(respond.data.properties, fixture.spec)).toMatch(/^“/)
  })

  it("groups by type and leaves the node itself out unless it is the target", () => {
    const groups = groupTargets({ targets: options, self: "find_customer", value: "" })

    expect(groups.map(([type]) => type)).toEqual(groups.map(([type]) => type).toSorted())
    expect(groups.flatMap(([, list]) => list).some((t) => t.id === "find_customer")).toBe(false)
    const loop = groupTargets({ targets: options, self: "find_customer", value: "find_customer" })

    expect(loop.flatMap(([, list]) => list).some((t) => t.id === "find_customer")).toBe(true)
    expect(canonical(groups.flatMap(([, l]) => l).length)).toBe(String(options.length - 1))
  })
})
