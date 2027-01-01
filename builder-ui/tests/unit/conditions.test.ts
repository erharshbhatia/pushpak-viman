// @vitest-environment jsdom
/**
 * The condition model: parse and print round-trip over every condition in the 12
 * stored graphs (edge `when`, node `guard`, BRANCH `switch`, policy rule `when`); either the
 * printed text means the same as the stored text, or the text is a custom expression. Plus the
 * subset itself, types → operators and values, the builder's edits, and the preview.
 */
import { cleanup, render as mountInDom, screen, within as inside } from "@testing-library/react"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"

import { tokenize } from "@/entities/flow/model/condition/parse"
import { dataScope, type ScopeEntry } from "@/entities/flow/model/data-scope"
import {
  addRow,
  asRoot,
  describeCondition,
  emptyRoot,
  enumValues,
  fieldLabel,
  fixedValues,
  itemFields,
  literalFor,
  operatorOf,
  operatorsFor,
  parseCondition,
  parseFieldPath,
  printCondition,
  removeAt,
  replaceRule,
  setJoin,
  typeKind,
  withField,
  withOperator,
  type Condition,
  type Group,
  type Rule,
} from "@/pages/draft/model/conditions"
import { ConditionBuilder } from "@/pages/draft/ui/conditions/ConditionBuilder"
import { defined } from "@/shared/lib/defined"

import { editorCatalogFixture } from "./editorFixtures"
import { graphFixture, graphFixtures } from "./fixtures"
import { objectAt, objectsAt } from "./support/json"
import { openList } from "./support/select"

interface Site {
  where: string
  kind: "when" | "guard" | "switch" | "policy"
  text: string
}

/** Every condition stored in the fixtures. */
function sites(): Site[] {
  const out: Site[] = []

  for (const g of graphFixtures()) {
    const nodes = objectAt(g.spec.nodes, `${g.graph_id}.nodes`)

    for (const [id, value] of Object.entries(nodes)) {
      const node = objectAt(value, `${g.graph_id}.${id}`)

      if (typeof node.guard === "string")
        out.push({ where: `${g.graph_id}.${id}.guard`, kind: "guard", text: node.guard })

      if (typeof node.switch === "string")
        out.push({ where: `${g.graph_id}.${id}.switch`, kind: "switch", text: node.switch })

      for (const [label, edge] of Object.entries(objectAt(node.edges ?? {}, "edges"))) {
        if (!Array.isArray(edge)) continue

        objectsAt(edge, `${id}.edges.${label}`).forEach((entry, i) => {
          if (typeof entry.when === "string")
            out.push({
              where: `${g.graph_id}.${id}.edges.${label}[${i}]`,
              kind: "when",
              text: entry.when,
            })
        })
      }
    }

    for (const [id, policy] of Object.entries(objectAt(g.spec.policies ?? {}, "policies"))) {
      objectsAt(objectAt(policy, id).rules ?? [], `${id}.rules`).forEach((rule, i) => {
        if (typeof rule.when === "string")
          out.push({
            where: `${g.graph_id}.policies.${id}.rules[${i}]`,
            kind: "policy",
            text: rule.when,
          })
      })
    }
  }

  return out
}

/** Tokens without parentheses and with strings by value: the same sequence means the same operands in the same order. */
function flatTokens(text: string): string[] {
  return tokenize(text)
    .filter((t) => !(t.t === "op" && (t.v === "(" || t.v === ")")) && t.t !== "end")
    .map((t) => (t.t === "string" ? `s:${t.v}` : t.t === "end" ? "" : `${t.t}:${t.v}`))
}

describe("round trip over the stored graphs", () => {
  const all = sites()

  it("finds every kind of condition site", () => {
    expect(all.length).toBeGreaterThan(40)
    expect(new Set(all.map((s) => s.kind))).toEqual(new Set(["when", "guard", "switch", "policy"]))
  })

  it("print(parse(x)) means x, or x is a custom expression", () => {
    let parsed = 0
    const custom: string[] = []

    for (const site of all) {
      if (site.kind === "switch") {
        const path = parseFieldPath(site.text)

        if (path === null) {
          custom.push(site.where)
          continue
        }

        expect(path, site.where).toBe(site.text.trim())
        parsed++
        continue
      }

      const result = parseCondition(site.text)

      if (!result.ok) {
        custom.push(`${site.where}: ${result.reason}`)
        continue
      }

      parsed++
      const printed = printCondition(result.condition)
      // The same model when read back, and the same operands and operators in the same order.
      const again = parseCondition(printed)

      expect(again.ok, `${site.where}: ${printed}`).toBe(true)

      if (again.ok) expect(again.condition, site.where).toEqual(result.condition)

      expect(flatTokens(printed), site.where).toEqual(flatTokens(site.text))
      // Deterministic: printing the printed text again changes nothing.
      expect(printCondition(asRoot(again.ok ? again.condition : null))).toBe(printed)
    }

    // The stored graphs are written the way the printer writes, so the text is unchanged too.
    for (const site of all.filter((s) => s.kind !== "switch")) {
      const result = parseCondition(site.text)

      if (result.ok) expect(printCondition(result.condition), site.where).toBe(site.text)
    }

    // Printed for whoever changes the parser: how many of the stored conditions open in the builder.
    console.info(
      `conditions: ${parsed} of ${all.length} parse (${custom.length} custom)\n  ${custom.join("\n  ")}`,
    )
    expect(parsed + custom.length).toBe(all.length)
    // Only the policies' `true` rows (shown as the "Otherwise" row) and one guard that does
    // arithmetic stay custom.
    expect(parsed).toBeGreaterThanOrEqual(41)
    expect(custom.filter((c) => !c.includes(".policies.")).map((c) => c.split(":")[0])).toEqual([
      "usage_and_cost.tell_idle.guard",
    ])
  })

  it("opens every one of restart_instance's BRANCH conditions in the builder", () => {
    const nodes = objectAt(graphFixture("restart_instance").spec.nodes, "nodes")
    const branches = Object.entries(nodes)
      .map(([id, n]) => [id, objectAt(n, id)] as const)
      .filter(([, n]) => n.type === "BRANCH")

    expect(branches.length).toBeGreaterThan(5)

    for (const [id, node] of branches) {
      if (typeof node.switch === "string") expect(parseFieldPath(node.switch), id).not.toBeNull()

      for (const entry of objectsAt(objectAt(node.edges, `${id}.edges`).next ?? [], id))
        if (typeof entry.when === "string")
          expect(parseCondition(entry.when).ok, `${id}: ${entry.when}`).toBe(true)
    }
  })
})

const ok = (text: string): Condition => {
  const result = parseCondition(text)

  if (!result.ok) throw new Error(`${text}: ${result.reason}`)

  return result.condition
}

describe("the subset", () => {
  it.each([
    ["ctx.region == 'EU'", "ctx.region == 'EU'"],
    ['ctx.region=="EU"', "ctx.region == 'EU'"],
    ["ctx.tries > 2", "ctx.tries > 2"],
    ["ctx.amount <= 100.50", "ctx.amount <= 100.50"],
    ["ctx.delta >= -1", "ctx.delta >= -1"],
    ["ctx.a != params.b", "ctx.a != params.b"],
    ["ctx.a < ctx.b", "ctx.a < ctx.b"],
    ["ctx.s in ['A', 'B']", "ctx.s in ['A', 'B']"],
    ["!(ctx.s in ['A'])", "!(ctx.s in ['A'])"],
    ["has(ctx.x)", "has(ctx.x)"],
    ["!has(ctx.x)", "!has(ctx.x)"],
    ["ctx.flag", "ctx.flag"],
    ["!ctx.flag", "!ctx.flag"],
    ["ctx.flag == true", "ctx.flag == true"],
    ["size(ctx.list) == 2", "size(ctx.list) == 2"],
    ["size(ctx.list) > 0", "size(ctx.list) > 0"],
    ["count(ctx.list) >= 2", "count(ctx.list) >= 2"],
    ["a.b && c.d || e.f", "(a.b && c.d) || e.f"],
    ["a.b && (c.d || e.f)", "a.b && (c.d || e.f)"],
    ["!(ctx.a == 1 && ctx.b == 2)", "!(ctx.a == 1 && ctx.b == 2)"],
    ["ctx.s == 'it\\'s'", "ctx.s == 'it\\'s'"],
    ["(ctx.a == 1)", "ctx.a == 1"],
    // Items of a list, patterns, within(), time offsets, "is in the list".
    ["ctx.x.exists(o, o.status == 'A')", "ctx.x.exists(o, o.status == 'A')"],
    [
      "!ctx.x.exists(o, o.status == 'A' && o.n > 2)",
      "!ctx.x.exists(o, o.status == 'A' && o.n > 2)",
    ],
    ["ctx.x.all(o, o.ok)", "ctx.x.all(o, o.ok)"],
    ["ctx.p.matches('^a$')", "ctx.p.matches('^a$')"],
    ["!ctx.p.matches('^[0-9]{4}$')", "!ctx.p.matches('^[0-9]{4}$')"],
    ["within(ctx.a, ctx.b, 10)", "within(ctx.a, ctx.b, 10)"],
    ["!within(ctx.a, 100, params.band)", "!within(ctx.a, 100, params.band)"],
    ["now < ctx.t + duration('15m')", "now < ctx.t + duration('15m')"],
    ["ctx.t >= now + duration('2h')", "ctx.t >= now + duration('2h')"],
    ["now < ctx.t + duration(params.wait)", "now < ctx.t + duration(params.wait)"],
    [
      "now < ctx.t + duration(string(params.mins) + 'm')",
      "now < ctx.t + duration(string(params.mins) + 'm')",
    ],
    ["ctx.a in ctx.list", "ctx.a in ctx.list"],
    ["!(ctx.a in ctx.list)", "!(ctx.a in ctx.list)"],
  ])("%s → %s", (text, printed) => {
    expect(printCondition(ok(text))).toBe(printed)
  })

  it.each([
    "true",
    "ctx.x.exists_one(o, o.ok)",
    "!ctx.x.all(o, o.ok)",
    "ctx.x.exists(o.p, o.ok)",
    "ctx.p.matches(params.re)",
    "matches(ctx.p, '^a$')",
    "within(ctx.a, ctx.b)",
    "within(ctx.a, 'x', 10)",
    "now < ctx.t + duration('soon')",
    "now == ctx.t + duration('15m')",
    "now < ctx.t + 15",
    "ctx.a + 1 > 2",
    "ctx.a ? ctx.b : ctx.c",
    "ctx.list[0] == 1",
    "ctx.a == ctx.b == ctx.c",
    "1 == ctx.a",
    "!ctx.a == ctx.b",
    "size(ctx.l) > 1.5",
    "ctx.a == null",
    "ctx.a == 2u",
    "r'raw' == ctx.a",
    "size(ctx.l).x > 1",
    "!!ctx.a",
    "",
    "ctx.a > 1e5",
    "ctx.a == 1E2",
    "ctx.a in []",
    "!(ctx.a in [])",
    "size(ctx.l) > 99999999999999999999",
  ])("%s is custom", (text) => {
    expect(parseCondition(text).ok).toBe(false)
  })

  it("whatever parses also prints (no rule is dropped on the next edit)", () => {
    for (const text of [
      "ctx.a > 1.5",
      "ctx.a in ['x']",
      "size(ctx.l) == 0",
      "!ctx.a",
      "ctx.a == -2",
    ]) {
      const result = parseCondition(text)

      expect(result.ok, text).toBe(true)

      if (result.ok) expect(printCondition(result.condition), text).not.toBe("")
    }
  })

  it("reads a BRANCH switch as a plain field path, or not at all", () => {
    expect(parseFieldPath("ctx.progress.status")).toBe("ctx.progress.status")
    expect(parseFieldPath(" ctx.route.route ")).toBe("ctx.route.route")
    expect(parseFieldPath("ctx.a == 'X'")).toBeNull()
    expect(parseFieldPath("first(ctx.list)")).toBeNull()
  })
})

describe("types, operators and values", () => {
  const callback = "enum[PLANNED, DONE, FAILED, EXPIRED, ABANDONED]"

  it("classifies types", () => {
    expect(typeKind(callback)).toBe("enum")
    expect(typeKind("bool")).toBe("bool")
    expect(typeKind("int")).toBe("number")
    expect(typeKind("decimal")).toBe("number")
    expect(typeKind("string")).toBe("string")
    expect(typeKind("datetime")).toBe("time")
    expect(typeKind("list<gpucloud.Instance>")).toBe("list")
    expect(typeKind("local.Cooldown")).toBe("object")
    expect(typeKind(null)).toBe("unknown")
    expect(enumValues(callback)).toEqual(["PLANNED", "DONE", "FAILED", "EXPIRED", "ABANDONED"])
    expect(fixedValues("bool")).toEqual(["true", "false"])
    expect(fixedValues("string")).toBeNull()
  })

  it("filters operators by type", () => {
    expect(operatorsFor({ type: callback })).toEqual([
      "eq",
      "ne",
      "in",
      "not_in",
      "in_list",
      "not_in_list",
      "exists",
      "not_exists",
    ])
    expect(operatorsFor({ type: "string" })).toEqual(
      expect.arrayContaining(["matches", "not_matches", "in_list"]),
    )
    expect(operatorsFor({ type: "decimal" })).toEqual(
      expect.arrayContaining(["within", "not_within"]),
    )
    expect(operatorsFor({ type: "datetime" })).toEqual(
      expect.arrayContaining(["ago_lt", "ago_ge", "ahead_lt", "ahead_ge"]),
    )
    expect(operatorsFor({ type: "list<x>" })).toEqual(
      expect.arrayContaining(["any_item", "no_item", "all_items"]),
    )
    expect(operatorsFor({ type: "bool" })).toContain("is_true")
    expect(operatorsFor({ type: "int" })).toContain("gt")
    expect(operatorsFor({ type: "string" })).not.toContain("gt")
    expect(operatorsFor({ type: "list<x>" })).toEqual(
      expect.arrayContaining(["not_empty", "size_eq"]),
    )
    expect(operatorsFor({ type: "local.T" })).toEqual(["exists", "not_exists"])
    // has() needs a selection: no "exists" on a bare name such as now or result.
    expect(operatorsFor({ type: "datetime", current: undefined, path: "now" })).not.toContain(
      "exists",
    )
    expect(operatorsFor({ type: null, current: undefined, path: "result" })).not.toContain("exists")
    expect(operatorsFor({ type: null, current: undefined, path: "result.code" })).toContain(
      "exists",
    )
    // A rule keeps its operator in the list even when the type would not offer it.
    expect(operatorsFor({ type: "string", current: "gt" })).toContain("gt")
  })

  it("turns typed values into literals of the field type", () => {
    expect(literalFor({ type: callback, text: "DONE" })).toEqual({ kind: "string", value: "DONE" })
    expect(literalFor({ type: "int", text: "3" })).toEqual({ kind: "number", text: "3" })
    expect(literalFor({ type: "bool", text: "true" })).toEqual({ kind: "bool", value: true })
    expect(literalFor({ type: "string", text: "it's" })).toEqual({ kind: "string", value: "it's" })
    expect(literalFor({ type: null, text: "3", previous: { kind: "number", text: "2" } })).toEqual({
      kind: "number",
      text: "3",
    })
    expect(literalFor({ type: null, text: "3" })).toEqual({ kind: "string", value: "3" })
  })

  it("switches operators keeping what fits", () => {
    const rule: Rule = {
      kind: "compare",
      field: "ctx.s",
      op: "==",
      right: { kind: "literal", literal: { kind: "string", value: "A" } },
    }

    expect(withOperator(rule, "ne")).toMatchObject({ op: "!=", right: rule.right })
    expect(withOperator(rule, "not_in")).toEqual({
      kind: "in",
      field: "ctx.s",
      negated: true,
      values: [],
    })
    expect(withOperator(rule, "not_empty")).toEqual({
      kind: "size",
      field: "ctx.s",
      fn: "size",
      op: ">",
      n: 0,
    })
    expect(operatorOf(withOperator(rule, "empty"))).toBe("empty")
    expect(operatorOf(withOperator(rule, "size_ge"))).toBe("size_ge")
    expect(operatorOf({ kind: "size", field: "x", fn: "count", op: ">", n: 0 })).toBe("not_empty")
  })

  it("a new field keeps the operator if its type offers it, else takes the type default", () => {
    const spec = graphFixture("restart_instance").spec
    const fields = dataScope({ spec, namedTypes: editorCatalogFixture().types })
    const start: Rule = { kind: "compare", field: "", op: "==", right: null }
    const status = withField({ rule: start, path: "ctx.progress.status", fields })

    expect(status).toEqual({ kind: "compare", field: "ctx.progress.status", op: "==", right: null })
    expect(withField({ rule: status, path: "ctx.cooldown.blocked", fields })).toEqual({
      kind: "truthy",
      field: "ctx.cooldown.blocked",
      negated: false,
    })
    expect(withField({ rule: status, path: "ctx.instances", fields })).toMatchObject({
      kind: "size",
      op: ">",
      n: 0,
    })
  })

  it("labels fields in words", () => {
    expect(fieldLabel("ctx.progress.status")).toBe("the progress status")
    expect(fieldLabel("ctx.tries")).toBe("tries")
    expect(fieldLabel("params.max_rechecks")).toBe("max rechecks (parameter)")
  })
})

/** `condition` when it is of kind `kind`; throws naming the kind it is otherwise. */
function ofKind<K extends Condition["kind"]>(
  condition: Condition,
  kind: K,
): Extract<Condition, { kind: K }> {
  const isOfKind = (c: Condition): c is Extract<Condition, { kind: K }> => c.kind === kind

  if (!isOfKind(condition)) throw new Error(`expected a ${kind} rule, got ${condition.kind}`)

  return condition
}

function ok2(text: string): Condition {
  const result = parseCondition(text)

  if (!result.ok) throw new Error(`${text}: ${result.reason}`)

  return result.condition
}

const rule = (field: string, op: "==" | ">", value: string | number): Rule => ({
  kind: "compare",
  field,
  op,
  right: {
    kind: "literal",
    literal:
      typeof value === "number"
        ? { kind: "number", text: String(value) }
        : { kind: "string", value },
  },
})

describe("the builder model", () => {
  it("describes in plain English", () => {
    const root: Group = {
      kind: "group",
      join: "and",
      negated: false,
      items: [rule("ctx.progress.status", "==", "DONE"), rule("ctx.tries", ">", 2)],
    }

    expect(describeCondition(root)).toBe("the progress status is DONE and tries is more than 2")
    expect(
      describeCondition({ kind: "size", field: "ctx.accounts", fn: "count", op: "==", n: 1 }),
    ).toBe("accounts has exactly 1 item")
    expect(
      describeCondition({
        kind: "in",
        field: "ctx.m",
        negated: false,
        values: [
          { kind: "string", value: "A" },
          { kind: "string", value: "B" },
        ],
      }),
    ).toBe("m is one of A or B")
    expect(describeCondition({ kind: "exists", field: "ctx.x", negated: true })).toBe(
      "x does not exist",
    )
  })

  it("prints only finished rows", () => {
    let root = asRoot(null)

    expect(printCondition(root)).toBe("")
    root = replaceRule({ root, position: [0], rule: rule("ctx.tries", ">", 2) })
    root = addRow({ root, position: [], join: "and" })
    expect(root.items).toHaveLength(2)
    expect(printCondition(root)).toBe("ctx.tries > 2")
    root = replaceRule({ root, position: [1], rule: rule("ctx.region", "==", "EU") })
    expect(printCondition(root)).toBe("ctx.tries > 2 && ctx.region == 'EU'")
  })

  it('"+ or" on an and-group wraps it; "+ and" inside stays inside', () => {
    let root: Group = {
      kind: "group",
      join: "and",
      negated: false,
      items: [rule("a.a", "==", 1), rule("b.b", "==", 2)],
    }

    root = addRow({ root, position: [], join: "or" })
    root = replaceRule({ root, position: [1], rule: rule("c.c", "==", 3) })
    expect(printCondition(root)).toBe("(a.a == 1 && b.b == 2) || c.c == 3")
    root = addRow({ root, position: [0], join: "and" })
    root = replaceRule({ root, position: [0, 2], rule: rule("d.d", "==", 4) })
    expect(printCondition(root)).toBe("(a.a == 1 && b.b == 2 && d.d == 4) || c.c == 3")
    // + or on the nested and-group adds beside it in the or-parent.
    root = addRow({ root, position: [0], join: "or" })
    expect(root.items).toHaveLength(3)
    root = setJoin({ root, position: [], join: "and" })
    expect(printCondition(root)).toBe("(a.a == 1 && b.b == 2 && d.d == 4) && c.c == 3")
  })

  it('"+ and" next to a negated group adds beside it, not inside the negation', () => {
    let root = asRoot(ok2("!(a.a == 1) || b.b == 2"))

    root = addRow({ root, position: [0], join: "and" })
    root = replaceRule({ root, position: [0, 1], rule: rule("c.c", "==", 3) })
    expect(printCondition(root)).toBe("(!(a.a == 1) && c.c == 3) || b.b == 2")
  })

  it("removing rows collapses groups and can empty the root", () => {
    let root: Group = {
      kind: "group",
      join: "or",
      negated: false,
      items: [rule("a.a", "==", 1), rule("b.b", "==", 2)],
    }

    root = removeAt(root, [0])
    expect(printCondition(root)).toBe("b.b == 2")
    root = removeAt(root, [0])
    expect(root.items).toEqual([])
    expect(printCondition(root)).toBe("")
    expect(emptyRoot().items).toEqual([])
  })
})

describe("<ConditionBuilder>", () => {
  const spec = graphFixture("restart_instance").spec
  const fields = dataScope({ spec, namedTypes: editorCatalogFixture().types })
  const builder = (value: string, optional = false) =>
    createElement(ConditionBuilder, {
      value,
      onChange: () => undefined,
      fields,
      testId: "c",
      optional,
      emptyText: "Always runs.",
      renderExpression: () => createElement("textarea", { "data-testid": "c" }),
    })
  const render = (value: string, optional = false) => renderToStaticMarkup(builder(value, optional))
  /** Mounted in jsdom, so a dropdown can be opened. */
  const mount = (value: string) => mountInDom(builder(value))

  it("shows a parsed condition as rows with a preview", async () => {
    const html = render("ctx.after_failure == 'TRY_AGAIN'")

    expect(html).toContain('data-testid="c-builder"')
    expect(html).toContain('data-testid="c-rule-0-field"')
    expect(html).toContain("when after failure is TRY_AGAIN")
    expect(html).toContain("Show formula")
    // The enum's values are a dropdown.
    mount("ctx.after_failure == 'TRY_AGAIN'")
    const values = await openList(screen.getByTestId("c-rule-0-value"))

    expect(inside(values).getByRole("option", { name: "OPEN_TICKET" })).toBeTruthy()
    cleanup()
  })

  it('shows a custom rule read-only with "Show formula"', () => {
    const html = render("ctx.incidents.exists_one(c, c.muted)")

    expect(html).toContain('data-testid="c-custom"')
    expect(html).toContain("custom rule")
    expect(html).not.toContain("exists_one")
    expect(html).toContain("Show formula")
    expect(html).not.toContain("c-rule-0")
  })

  it("starts empty: one row, or (optional) a button and the empty text", () => {
    expect(render("")).toContain('data-testid="c-rule-0-field"')
    const optional = render("", true)

    expect(optional).toContain("Always runs.")
    expect(optional).toContain("+ add a condition")
  })
})

describe("list, pattern and time row kinds", () => {
  const spec = graphFixture("diagnose_gpu_issue").spec
  const fields = dataScope({ spec, namedTypes: editorCatalogFixture().types })
  const builder = (value: string) =>
    createElement(ConditionBuilder, {
      value,
      onChange: () => undefined,
      fields,
      testId: "c",
      renderExpression: () => null,
    })
  const render = (value: string) => renderToStaticMarkup(builder(value))
  /** Mounted in jsdom, so a dropdown can be opened. */
  const mount = (value: string) => mountInDom(builder(value))

  it("describes the new kinds in plain words", () => {
    expect(
      describeCondition(ok2("ctx.incidents.exists(c, c.muted && c.severity == 'MAJOR')")),
    ).toBe("incidents has an item where (its muted is yes and its severity is MAJOR)")
    expect(describeCondition(ok2("!ctx.list.exists(o, o.ok)"))).toBe(
      "list has no item where its ok is yes",
    )
    expect(describeCondition(ok2("ctx.usage.period.matches('^[0-9]{4}-[0-9]{2}$')"))).toBe(
      "the usage period matches the pattern of a year and month (YYYY-MM)",
    )
    expect(describeCondition(ok2("ctx.mail.matches('^[^@ ]+@[^@ ]+[.][^@ ]+$')"))).toBe(
      "mail matches the pattern of an email address",
    )
    expect(describeCondition(ok2("within(ctx.hours, ctx.last_month, params.band_pct)"))).toBe(
      "hours is within band pct (parameter)% of last month",
    )
    expect(describeCondition(ok2("now < ctx.rest.at + duration('90m')"))).toBe(
      "the rest at is less than 1 hour 30 minutes ago",
    )
    expect(
      describeCondition(ok2("now < ctx.rest.at + duration(string(params.rest_minutes) + 'm')")),
    ).toBe("the rest at is less than rest minutes (parameter) minutes ago")
    expect(describeCondition(ok2("ctx.due >= now + duration('2d')"))).toBe(
      "due is at least 2 days from now",
    )
    expect(describeCondition(ok2("ctx.code in ctx.allowed"))).toBe("code is in the list allowed")
  })

  it("switches to the new operators keeping the field, and prints once complete", () => {
    const start: Rule = { kind: "compare", field: "ctx.incidents", op: "==", right: null }
    const items = withOperator(start, "any_item")

    expect(items).toEqual({
      kind: "items",
      field: "ctx.incidents",
      quantifier: "any",
      variable: "item",
      where: null,
    })
    expect(printCondition(items)).toBe("")
    const filled: Rule = { ...ofKind(items, "items"), where: ok2("item.muted") }

    expect(printCondition(filled)).toBe("ctx.incidents.exists(item, item.muted)")
    expect(printCondition(withOperator(filled, "no_item"))).toBe(
      "!ctx.incidents.exists(item, item.muted)",
    )
    expect(printCondition(withOperator(filled, "all_items"))).toBe(
      "ctx.incidents.all(item, item.muted)",
    )
    const time = withOperator({ ...start, field: "ctx.at" }, "ago_ge")

    expect(time).toMatchObject({ kind: "time", anchor: "ago", op: ">=", duration: null })
    expect(
      printCondition({ ...ofKind(time, "time"), duration: { kind: "fixed", text: "15m" } }),
    ).toBe("now >= ctx.at + duration('15m')")
    expect(operatorOf(ofKind(ok2("ctx.t <= now + duration('1h')"), "time"))).toBe("ahead_le")
    const pattern = withOperator({ ...start, field: "ctx.s" }, "matches")

    expect(printCondition({ ...ofKind(pattern, "matches"), pattern: "^[0-9]{4}$" })).toBe(
      "ctx.s.matches('^[0-9]{4}$')",
    )
    const within = withOperator({ ...start, field: "ctx.n" }, "within")

    expect(printCondition(within)).toBe("")
    expect(
      printCondition({
        ...ofKind(within, "within"),
        other: { kind: "path", path: "ctx.m" },
        pct: { kind: "literal", literal: { kind: "number", text: "10" } },
      }),
    ).toBe("within(ctx.n, ctx.m, 10)")
    expect(
      printCondition({ ...ofKind(withOperator(start, "not_in_list"), "member"), list: "ctx.l" }),
    ).toBe("!(ctx.incidents in ctx.l)")
  })

  it('offers the fields of the item inside "has an item where"', () => {
    const scope = itemFields({
      fields,
      listPath: "ctx.incidents",
      variable: "c",
      where: ok2("c.zzz"),
    })
    const paths = scope.map((f) => f.path)

    expect(paths[0]).toBe("c")
    expect(defined(scope[0], "first scope item").type).toBe("gpucloud.Incident")
    expect(paths).toContain("c.status")
    expect(paths).toContain("c.severity")
    expect(paths).toContain("c.zzz")
    expect(paths).toContain("ctx.health.status")
  })

  it("offers an item's fields when no single saved value has the item's type", () => {
    const list: ScopeEntry = {
      path: "ctx.health.gpus",
      type: "list<gpucloud.GpuHealth>",
      origin: "context",
      itemFields: [{ name: "thermal_throttling", type: "bool", label: "Thermal throttling" }],
    }
    const scope = itemFields({ fields: [list], listPath: list.path, variable: "item", where: null })

    expect(scope).toContainEqual({
      path: "item.thermal_throttling",
      type: "bool",
      origin: "local",
      label: "Each item › Thermal throttling",
    })
  })

  it("renders an items row with its nested rows, a pattern row and a time row", async () => {
    const items = render("ctx.incidents.exists(c, c.muted && c.severity == 'MAJOR')")

    expect(items).toContain('data-testid="c-rule-0-where"')
    expect(items).toContain('data-testid="c-rule-0-where-rule-1-field"')
    mount("ctx.incidents.exists(c, c.muted && c.severity == 'MAJOR')")
    const nested = await openList(screen.getByTestId("c-rule-0-where-rule-1-field"))

    expect(
      inside(nested)
        .getAllByRole("group")
        .map((group) => group.firstChild?.textContent),
    ).toContain("Each item")
    expect(nested.textContent).toContain("another field of the item…")
    cleanup()
    const pattern = render("ctx.period.matches('^[0-9]{4}-[0-9]{2}$')")

    expect(pattern).toContain("year and month (YYYY-MM)")
    expect(pattern).not.toContain("c-rule-0-pattern-text")
    const custom = render("ctx.period.matches('^Q[1-4]$')")

    expect(custom).toContain('data-testid="c-rule-0-pattern-text"')
    const time = render("now < ctx.health.observed_at + duration('15m')")

    expect(time).toContain('data-testid="c-rule-0-unit"')
    expect(time).toContain("is less than 15 minutes ago")
  })
})
