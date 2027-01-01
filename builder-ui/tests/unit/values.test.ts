import { describe, expect, it } from "vitest"

import { parseStringList, parseStringLiteral, quoteString } from "@/entities/flow/model/cel-literal"
import { describeSeconds, readDuration, writeAmount } from "@/entities/flow/model/duration"
import {
  CODE_SENTENCES,
  groupByNode,
  plainDiagnostic,
  plainFinding,
} from "@/entities/flow/model/plain-errors"
import { VALIDATION_CODES } from "@/features/help/model/content/reference"
import {
  cellKindOf,
  columnTypes,
  policyTable,
  readCell,
  writeCell,
  isOtherwise,
} from "@/pages/draft/model/settings/policy-table"
import {
  applyCollectPreset,
  COLLECT_PRESETS,
  collectPreset,
  EXTRACT_WORDS,
  followSaveAs,
  matchCollectPreset,
} from "@/pages/draft/model/values/collect-presets"
import {
  emptyHelper,
  printHelper,
  readHelper,
  type Helper,
} from "@/pages/draft/model/values/helpers"
import {
  defaultKey,
  identityInputs,
  isAutomaticKey,
  keyInputNames,
  keyInputsOf,
} from "@/pages/draft/model/values/idempotency"
import { joinText, PRESETS, presetById } from "@/pages/draft/model/values/presets"
import {
  normaliseCode,
  readReasonCodes,
  reasonCodesIn,
  writeReasonCodes,
} from "@/pages/draft/model/values/reason-codes"
import { encodeTemplate, readTemplate } from "@/pages/draft/model/values/template"
import {
  detectValue,
  encodeValue,
  VALUE_MODES,
  type ValueMode,
} from "@/pages/draft/model/values/value-mode"
import { defined } from "@/shared/lib/defined"
/**
 * Value widgets: every value field of the 12 stored-graph fixtures opens in a mode
 * and writes back unchanged; durations, reason codes, duplicate-prevention keys and policy
 * cells read and write losslessly; plain-language errors cover every validation code and the
 * engine's common messages; presets build the formulas they promise.
 */
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { graphFixtures } from "./fixtures"

/** `helper` when it is of kind `kind`; throws naming the kind it is otherwise. */
function ofKind<K extends Helper["kind"]>(helper: Helper, kind: K): Extract<Helper, { kind: K }> {
  const isOfKind = (h: Helper): h is Extract<Helper, { kind: K }> => h.kind === kind

  if (!isOfKind(helper)) throw new Error(`expected a ${kind} helper, got ${helper.kind}`)

  return helper
}

interface ValueSite {
  where: string
  value: JsonValue
}

/** Every field the value input edits, in every fixture node. */
function valueSites(): ValueSite[] {
  const out: ValueSite[] = []

  for (const graph of graphFixtures()) {
    for (const [nodeId, raw] of Object.entries(asObject(graph.spec.nodes))) {
      const node = asObject(raw)
      const at = (field: string) => `${graph.graph_id}.${nodeId}.${field}`
      const map = (field: string, value: JsonValue | undefined) => {
        for (const [key, v] of Object.entries(asObject(value)))
          out.push({ where: `${at(field)}.${key}`, value: v })
      }

      switch (node.type) {
        case "SET":
          map("set", node.set)
          break
        case "ACT":
        case "SUBGRAPH":
          map("input", node.input)
          break
        case "FETCH":
          for (const [call, c] of Object.entries(asObject(node.calls)))
            map(`calls.${call}.input`, asObject(c).input)

          break
        case "COMPLETE":
          map("output", node.output)
          break
      }

      for (const field of ["reason", "from", "first", "max_attempts"]) {
        const v = node[field]

        if (
          v !== undefined &&
          v !== null &&
          typeof node.type === "string" &&
          ["FAIL", "EXTRACT", "CHOOSE", "COLLECT"].includes(node.type)
        ) {
          out.push({ where: at(field), value: v })
        }
      }
    }
  }

  return out
}

describe("value modes over the stored graphs", () => {
  const sites = valueSites()

  it("finds the value fields of all 12 fixtures", () => {
    expect(graphFixtures()).toHaveLength(12)
    expect(sites.length).toBeGreaterThan(190)
  })

  it("writes every stored value back unchanged (lossless round trip)", () => {
    const modes = new Map<ValueMode, number>(VALUE_MODES.map((m) => [m, 0]))
    const formulas: string[] = []

    for (const site of sites) {
      const state = detectValue(site.value)

      modes.set(state.mode, (modes.get(state.mode) ?? 0) + 1)

      if (state.mode === "formula") formulas.push(`${site.where}: ${JSON.stringify(site.value)}`)

      expect(
        encodeValue({ mode: state.mode, text: state.text, previous: site.value }),
        site.where,
      ).toEqual(site.value)
    }

    const plain = sites.length - (modes.get("formula") ?? 0)

    console.info(
      `value round trip: ${sites.length}/${sites.length} unchanged; ${plain} (${Math.round(
        (plain / sites.length) * 100,
      )}%) open without a formula`,
      Object.fromEntries(modes),
      `\n  still formulas:\n  ${formulas.join("\n  ")}`,
    )
    // All but the bespoke ones (records, a duration built from a parameter, one
    // conditional join) open in a plain mode.
    expect(plain / sites.length).toBeGreaterThan(0.95)
  })

  it("detects each mode by parsing", () => {
    expect(detectValue("'x'")).toEqual({ mode: "text", text: "x" })
    expect(detectValue("'it\\'s'")).toEqual({ mode: "text", text: "it's" })
    expect(detectValue("''")).toEqual({ mode: "text", text: "" })
    expect(detectValue(3)).toEqual({ mode: "number", text: "3" })
    expect(detectValue("3")).toEqual({ mode: "number", text: "3" })
    expect(detectValue(true)).toEqual({ mode: "bool", text: "true" })
    expect(detectValue("ctx.a.b")).toEqual({ mode: "field", text: "ctx.a.b" })
    expect(detectValue("input.topic")).toEqual({ mode: "field", text: "input.topic" })
    expect(detectValue("params.x")).toEqual({ mode: "param", text: "x" })
    expect(detectValue("'a' + ctx.b")).toEqual({ mode: "template", text: "a{{ctx.b}}" })
    expect(detectValue("'a' + 'b'").mode).toBe("formula")
    expect(detectValue('"x"').mode).toBe("formula") // writing it back would change the quotes
    expect(detectValue("ctx.accounts[0]")).toEqual({ mode: "helper", text: "ctx.accounts[0]" })
    expect(detectValue("ctx.accounts[1]").mode).toBe("formula")
    expect(detectValue("[]")).toEqual({ mode: "list", text: "" })
    expect(detectValue("['a', 'b c']")).toEqual({ mode: "list", text: "a\nb c" })
    expect(detectValue("UNKNOWN")).toEqual({ mode: "unknown", text: "" })
    expect(detectValue(undefined, "text")).toEqual({ mode: "text", text: "" })
  })

  it("quotes and escapes text automatically", () => {
    expect(encodeValue({ mode: "text", text: "Paid", previous: undefined })).toBe("'Paid'")
    expect(encodeValue({ mode: "text", text: "it's a \\ test\nnext", previous: undefined })).toBe(
      "'it\\'s a \\\\ test\\nnext'",
    )
    expect(parseStringLiteral(quoteString("it's a \\ test\nnext"))).toBe("it's a \\ test\nnext")
    expect(encodeValue({ mode: "number", text: "7", previous: undefined })).toBe(7)
    expect(encodeValue({ mode: "number", text: "7", previous: "3" })).toBe("7")
    expect(encodeValue({ mode: "bool", text: "false", previous: undefined })).toBe(false)
    expect(encodeValue({ mode: "param", text: "max", previous: undefined })).toBe("params.max")
    expect(encodeValue({ mode: "field", text: "", previous: null })).toBeNull()
  })
})

describe("durations", () => {
  const stored = graphFixtures().flatMap((g) =>
    Object.values(asObject(g.spec.nodes)).flatMap((raw) => {
      const node = asObject(raw)

      return ["duration", "timeout", "sla", "prompt_ttl", "deadline"]
        .map((k) => node[k])
        .filter((v): v is JsonValue => v !== undefined && v !== null)
    }),
  )

  it("reads every stored duration as an amount or a parameter, and writes it back unchanged", () => {
    expect(stored.length).toBeGreaterThan(10)

    for (const value of stored) {
      const state = readDuration(value)

      expect(["amount", "param"]).toContain(state.mode)

      if (state.mode === "amount")
        expect(writeAmount({ amount: state.amount, unit: state.unit, previous: value })).toEqual(
          value,
        )
    }
  })

  it("shows composite literals in the largest whole unit, and echoes them in words", () => {
    expect(readDuration("1h30m")).toMatchObject({ mode: "amount", amount: "90", unit: "m" })
    expect(readDuration(90)).toMatchObject({ mode: "amount", amount: "90", unit: "s" })
    expect(readDuration("params.wait")).toEqual({ mode: "param", name: "wait" })
    expect(readDuration("duration('1m')")).toMatchObject({ mode: "formula" })
    expect(describeSeconds(5400)).toBe("1 hour 30 minutes")
    expect(describeSeconds(86400 + 60)).toBe("1 day 1 minute")
    expect(describeSeconds(3)).toBe("3 seconds")
    expect(writeAmount({ amount: "2", unit: "h", previous: undefined })).toBe("2h")
    expect(writeAmount({ amount: "45", unit: "s", previous: 30 })).toBe(45)
    expect(writeAmount({ amount: "", unit: "m", previous: null })).toBeNull()
  })
})

describe("reason codes", () => {
  it("reads every stored HANDOFF list as tags and writes it back unchanged", () => {
    let seen = 0

    for (const g of graphFixtures()) {
      for (const raw of Object.values(asObject(g.spec.nodes))) {
        const node = asObject(raw)

        if (node.type !== "HANDOFF") continue

        seen++
        const codes = defined(readReasonCodes(node.reason_codes), "reason codes")

        expect(writeReasonCodes(codes)).toBe(node.reason_codes)
      }
    }

    expect(seen).toBeGreaterThan(5)
  })

  it("suggests the codes other graphs use, and normalises typed ones", () => {
    const codes = reasonCodesIn(graphFixtures().map((g) => g.spec))

    expect(codes).toContain("DATA_HALL_EMERGENCY")
    expect(codes).toEqual([...codes].toSorted())
    expect(normaliseCode(" not found ")).toBe("NOT_FOUND")
    expect(parseStringList("['A', \"B\"]")).toEqual(["A", "B"])
    expect(parseStringList("['A'] + x")).toBeNull()
    expect(readReasonCodes("ctx.codes")).toBeNull()
  })
})

describe("duplicate-prevention keys (automatic)", () => {
  const inputs = [
    { name: "account_id", type: "string", required: true },
    { name: "issue", type: "enum[NOT_RESPONDING, SLOW]", required: true },
    { name: "detail", type: "string", required: true },
    { name: "count", type: "int", required: true },
    { name: "mobile", type: "string", required: false },
  ]

  it("keys a request by its required inputs and the traversal, behind the node name", () => {
    const values = {
      account_id: "ctx.account.account_id",
      issue: "'SLOW'",
      detail: "turn.text",
      count: "ctx.n",
      mobile: "x",
    }

    expect(defaultKey({ name: "raise", inputs, values })).toBe(
      "'raise:' + ctx.account.account_id + ':' + 'SLOW' + ':' + turn.text + ':' + string(ctx.n) + ':' + traversal.id",
    )
    // Inputs without a value yet are left out; optional ones never count.
    expect(
      defaultKey({ name: "raise", inputs, values: { account_id: "ctx.account.account_id" } }),
    ).toBe("'raise:' + ctx.account.account_id + ':' + traversal.id")
    expect(keyInputNames(inputs, { account_id: "ctx.account.account_id", mobile: "x" })).toEqual([
      "account_id",
    ])
  })

  it("uses the inputs the tool marks as identifying the request, when it marks any", () => {
    const marked = inputs.map((i) =>
      i.name === "account_id" || i.name === "issue" ? { ...i, identity: true } : i,
    )

    expect(identityInputs(marked).map((i) => i.name)).toEqual(["account_id", "issue"])
    expect(
      defaultKey({
        name: "raise",
        inputs: marked,
        values: {
          account_id: "ctx.account.account_id",
          issue: "ctx.issue",
          detail: "turn.text",
        },
      }),
    ).toBe("'raise:' + ctx.account.account_id + ':' + ctx.issue + ':' + traversal.id")
    // The catalog's shape: `identity_inputs` names them on the tool.
    const fromCatalog = keyInputsOf({ inputs, identity_inputs: ["account_id", "issue"] })

    expect(identityInputs(fromCatalog).map((i) => i.name)).toEqual(["account_id", "issue"])
    expect(identityInputs(keyInputsOf({ inputs })).map((i) => i.name)).toEqual([
      "account_id",
      "issue",
      "detail",
      "count",
    ])
  })

  it("tells an automatic key from the author's own, whatever node name it was made under", () => {
    const values = { account_id: "ctx.account.account_id" }

    expect(
      isAutomaticKey({ source: defaultKey({ name: "old_name", inputs, values }), inputs, values }),
    ).toBe(true)
    expect(isAutomaticKey({ source: "", inputs, values })).toBe(true)
    expect(isAutomaticKey({ source: "'raise:' + conversation.id", inputs, values })).toBe(false)
    // The removed presets were wrong: neither is ever written again.
    expect(defaultKey({ name: "raise", inputs, values })).not.toContain("conversation.")

    // Stored keys of the fixtures are the authors' own (never rewritten on open).
    for (const g of graphFixtures()) {
      for (const raw of Object.values(asObject(g.spec.nodes))) {
        const key = asObject(raw).idempotency_key

        if (typeof key === "string")
          expect(isAutomaticKey({ source: key, inputs, values })).toBe(false)
      }
    }
  })
})

describe("policy cells", () => {
  it("types cells by their output and writes every stored cell back unchanged", () => {
    let cells = 0
    let literal = 0

    for (const g of graphFixtures()) {
      for (const raw of Object.values(asObject(g.spec.policies))) {
        const policy = asObject(raw)
        const table = policyTable(policy)
        const types = columnTypes(policy, table.columns)
        const rows: JsonObject[] = [
          ...table.rows.map((r) => r.then),
          ...(table.onUnknown ? [table.onUnknown] : []),
        ]

        for (const then of rows) {
          for (const column of table.columns) {
            const value = then[column]

            if (value === undefined) continue

            const kind = cellKindOf(types[column])
            const state = readCell(value, kind)

            cells++

            if (state.literal) literal++

            expect(writeCell({ kind, state, previous: value })).toEqual(value)
          }
        }

        expect(isOtherwise(defined(table.rows[table.rows.length - 1], "last table row"))).toBe(true)
      }
    }

    expect(cells).toBeGreaterThan(50)
    console.info(`policy cells: ${cells} round-tripped, ${literal} shown as plain values`)
  })

  it("writes a typed cell as the engine reads it", () => {
    expect(cellKindOf("enum[A, B]")).toEqual({ kind: "enum", options: ["A", "B"] })
    expect(
      writeCell({
        kind: { kind: "text" },
        state: { literal: true, text: "Rack Inspection" },
        previous: undefined,
      }),
    ).toBe("'Rack Inspection'")
    expect(
      writeCell({
        kind: { kind: "enum", options: ["RACK"] },
        state: { literal: true, text: "RACK" },
        previous: undefined,
      }),
    ).toBe("'RACK'")
    expect(
      writeCell({
        kind: { kind: "bool" },
        state: { literal: true, text: "true" },
        previous: undefined,
      }),
    ).toBe(true)
    expect(
      writeCell({
        kind: { kind: "text" },
        state: { literal: false, text: "params.code" },
        previous: undefined,
      }),
    ).toBe("params.code")
  })
})

const say = (code: string, message: string, yaml_path = "nodes.x", source?: string) =>
  plainDiagnostic({ d: { code, message, yaml_path, severity: "error" }, source }).sentence

describe("plain-language errors", () => {
  it("has a sentence for every validation code", () => {
    for (const code of Object.keys(VALIDATION_CODES))
      expect(lookup(CODE_SENTENCES, code), code).toBeTruthy()
  })

  it("turns common findings into plain sentences, code second", () => {
    expect(say("V001", "missing required field 'slot'", "nodes.ask_location.slot")).toBe(
      "‘ask_location’ needs to know where to save the answer.",
    )
    expect(
      say(
        "V001",
        "String should match pattern '^ctx(\\.[a-z_][a-zA-Z0-9_]*)+$'",
        "nodes.s.set.tries2",
      ),
    ).toBe("‘Tries2’ needs the name of a saved detail.")
    expect(say("V005", "expression 'Paid': unknown name 'Paid' (column 1)")).toContain(
      "Text values need quotes",
    )
    expect(say("V005", "expression 'ctx.a = 1': syntax error at column 7 (column 7)")).toBe(
      "Use == to compare (a single = is not allowed).",
    )
    expect(
      say("V005", "expression 'unexpected state': syntax error at column 12 (column 12)"),
    ).toBe("Text values need quotes — or pick Text mode.")
    expect(say("V016", "COLLECT node 'ask' is missing required edge label 'exhausted'")).toBe(
      "‘ask’ needs to say where it goes for “After too many tries”.",
    )
    expect(say("V003", "node 'orphan' is unreachable from the entry")).toContain(
      "Nothing leads to ‘orphan’",
    )
    const plain = plainDiagnostic({
      d: {
        code: "V009",
        message: "ACT node 'restart' has no idempotency_key",
        yaml_path: "nodes.restart",
      },
    })

    expect(plain).toMatchObject({
      sentence: "‘restart’ needs a duplicate-prevention key.",
      code: "V009",
      node: "restart",
    })
    expect(plain.detail).toContain("idempotency_key")
  })

  it("reads live-check messages with the source being checked", () => {
    expect(say("V005", "syntax error at column 3", "nodes.x.reason", "ctx.a == ")).toContain(
      "ends in the middle",
    )
    expect(say("V005", "syntax error", "f", "'open")).toContain("quote is not closed")
    expect(say("V005", "syntax error at column 5", "f", "a and b")).toContain("&&")
    expect(say("V005", "unknown function 'cnt'", "f", "cnt(x)")).toContain("no function ‘cnt’")
    expect(say("V005", "unknown parameter 'params.nope'")).toContain("Settings → Parameters")
    expect(say("V006", "reads undeclared ctx.nope", "f", "ctx.nope")).toContain(
      "Settings → Context",
    )
    expect(say("V005", "gpucloud.Account has no field 'x'")).toBe(
      "‘gpucloud.Account’ has no field ‘x’.",
    )
  })

  it("covers the messages of every code with a specific or a code sentence", () => {
    const examples: [string, string][] = [
      ["V002", "edge 'next' of 'a' points to unknown node 'b'"],
      ["V004", "node 'a' cannot reach a COMPLETE or FAIL node"],
      ["V007", "tool 'crm.x' needs input 'account_id'"],
      ["V008", "FETCH uses a write tool"],
      ["V010", "policy 'p' has no on_unknown"],
      ["V011", "unknown response 'r'"],
      ["V012", "subgraph reference 'x' must pin a version: '<id>@<version>'"],
      ["V013", "root graph declares no intents"],
      ["V014", "tool 'crm.x' is BLOCKED in 'PROD'"],
      ["V015", "unbounded cycle through a, b"],
      ["V017", "no prompt_ttl"],
      ["V018", "turn detour does not return"],
      ["B002", "intent served elsewhere"],
    ]

    for (const [code, message] of examples) {
      const sentence = say(code, message)

      expect(sentence, code).not.toBe(message)
      expect(sentence, code).not.toMatch(/V0\d\d/)
    }
  })

  it("groups findings by node, graph-level first", () => {
    const groups = groupByNode([
      { yaml_path: "nodes.a.tool" },
      { yaml_path: "entry" },
      { yaml_path: "nodes.b" },
      { yaml_path: "nodes.a.input.x" },
    ])

    expect(groups.map((g) => [g.node, g.items.length])).toEqual([
      [null, 1],
      ["a", 2],
      ["b", 1],
    ])
  })
})

const countTypeOf = (p: string) => (p === "ctx.count" ? "int" : "string")

describe("presets", () => {
  it("builds the common conditions and values", () => {
    expect(
      defined(presetById("text_not_empty"), "preset text_not_empty").build({ field: "turn.text" }),
    ).toBe("has(turn.text) && size(turn.text) > 0")
    expect(
      defined(presetById("length_between"), "preset length_between").build({
        field: "value",
        min: "2",
        max: "10",
      }),
    ).toBe("size(value) >= 2 && size(value) <= 10")
    expect(
      defined(presetById("list_one"), "preset list_one").build({ field: "ctx.accounts" }),
    ).toBe("size(ctx.accounts) == 1")
    expect(
      defined(presetById("value_exists"), "preset value_exists").build({ field: "ctx.order" }),
    ).toBe("has(ctx.order)")
    expect(PRESETS.map((p) => p.id)).toEqual(expect.arrayContaining(["join_text"]))
  })

  it("joins text and fields, wrapping non-text fields in string()", () => {
    expect(joinText("Customer reported: {{ctx.danger}}", countTypeOf)).toBe(
      "'Customer reported: ' + ctx.danger",
    )
    expect(joinText("{{ctx.count}} tries", countTypeOf)).toBe("string(ctx.count) + ' tries'")
    expect(joinText("", countTypeOf)).toBe("''")
  })
})

const kindOf = (source: string) => readHelper(source)?.kind ?? null

const totalTypeOf = (p: string) => (p === "ctx.total" ? "decimal" : "string")

describe("value helpers", () => {
  it("reads every helper shape the stored graphs use, and prints it back identically", () => {
    const cases: [string, string][] = [
      ["ctx.remaining[0]", "pick"],
      ["first(ctx.instances)", "pick"],
      ["ctx.accounts[0].account_id", "pick"],
      ["ctx.tickets.filter(c, c.open && c.category == 'MEMORY')[0]", "pick"],
      ["ctx.gpu.readings.filter(r, r.period == ctx.prev_period)[0].read_on", "pick"],
      ["last(ctx.history.entries.filter(e, e.period < ctx.sample_now.period)).period", "pick"],
      [
        "last(sort_by(ctx.job_history.jobs.filter(o, o.status == 'COMPLETED' && o.effective_from <= ctx.sample_now.taken_at), 'effective_from'))",
        "pick",
      ],
      ["input.next_questions.filter(q, !(q in input.asked))", "except"],
      ["ctx.tags.filter(t, t != 'spam')", "without"],
      ["input.asked + [ctx.next_question]", "append"],
      ["size(ctx.accounts)", "count"],
      ["count(ctx.accounts)", "count"],
      ["int(ctx.rating)", "convert"],
      ["string(ctx.total)", "convert"],
      ["double(ctx.amount)", "convert"],
      ["ctx.polls + 1", "plus"],
      ["has(ctx.last_method) ? ctx.last_method : UNKNOWN", "ifelse"],
      ["has(ctx.selected_quota) ? ctx.selected_quota.quota_id : 'NEW'", "ifelse"],
      ["has(ctx.new_limit) ? ctx.new_limit : null", "ifelse"],
      [
        "has(ctx.load_ok) ? (ctx.load_ok ? 'load accepted' : 'load disputed') : 'not asked'",
        "ifelse",
      ],
    ]

    for (const [source, kind] of cases) {
      expect(kindOf(source), source).toBe(kind)
      expect(printHelper(defined(readHelper(source), `helper ${source}`)), source).toBe(source)
    }
  })

  it("leaves what it cannot show exactly as a formula", () => {
    for (const source of [
      "ctx.list[1]",
      "ctx.a + ctx.b",
      "ctx.list.map(i, i.x)",
      "ctx.list.filter(i, i.ok)",
      "first(ctx.a, ctx.b)",
      "ctx.a ? 'x' + ctx.b : 'y'",
      "size(ctx.a)  ",
      "int(ctx.a + 1)",
    ])
      expect(readHelper(source), source).toBeNull()
  })

  it("builds each helper from its blanks, printing only when complete", () => {
    const pick = emptyHelper("pick")

    expect(printHelper(pick)).toBe("")
    expect(printHelper({ ...ofKind(pick, "pick"), list: "ctx.accounts" })).toBe("ctx.accounts[0]")
    expect(printHelper({ ...ofKind(emptyHelper("last"), "pick"), list: "ctx.l" })).toBe(
      "last(ctx.l)",
    )
    expect(
      printHelper({
        ...ofKind(emptyHelper("except"), "except"),
        list: "input.all",
        other: "input.asked",
      }),
    ).toBe("input.all.filter(item, !(item in input.asked))")
    expect(
      printHelper({
        ...ofKind(emptyHelper("append"), "append"),
        list: "input.asked",
        item: { kind: "path", path: "ctx.q" },
      }),
    ).toBe("input.asked + [ctx.q]")
    expect(
      printHelper({
        ...ofKind(emptyHelper("without"), "without"),
        list: "ctx.tags",
        item: { kind: "literal", literal: { kind: "string", value: "spam" } },
      }),
    ).toBe("ctx.tags.filter(item, item != 'spam')")
    expect(printHelper({ ...ofKind(emptyHelper("count"), "count"), list: "ctx.l" })).toBe(
      "size(ctx.l)",
    )
    expect(
      printHelper({ ...ofKind(emptyHelper("convert"), "convert"), to: "string", field: "ctx.n" }),
    ).toBe("string(ctx.n)")
    expect(printHelper({ ...ofKind(emptyHelper("plus"), "plus"), field: "ctx.tries" })).toBe(
      "ctx.tries + 1",
    )
    const ifelse: Helper = {
      kind: "ifelse",
      condition: { kind: "exists", field: "ctx.x", negated: false },
      then: { kind: "path", path: "ctx.x" },
      else: { kind: "literal", literal: { kind: "string", value: "none" } },
    }

    expect(printHelper(ifelse)).toBe("has(ctx.x) ? ctx.x : 'none'")
    expect(printHelper({ ...ifelse, else: null })).toBe("")
  })

  it("reads joins of text and fields as a template and writes them back unchanged", () => {
    const cases: [string, string][] = [
      ["'customer:' + ctx.account.account_id", "customer:{{ctx.account.account_id}}"],
      ["'Customer reported: ' + ctx.danger", "Customer reported: {{ctx.danger}}"],
      [
        "ctx.findings + '; largest change ' + ctx.diff.largest_change.component",
        "{{ctx.findings}}; largest change {{ctx.diff.largest_change.component}}",
      ],
      [
        "'hours ' + (has(input.diff.hours.prev) ? string(input.diff.hours.prev) : 'unknown') + ' -> ' + string(input.diff.hours.current)",
        "hours {{input.diff.hours.prev or unknown}} -> {{input.diff.hours.current}}",
      ],
    ]

    for (const [source, template] of cases) {
      expect(readTemplate(source), source).toBe(template)
      expect(encodeTemplate({ template, previous: source })).toBe(source)
    }

    // A new template wraps fields by their type, and a fallback writes has() ? … : '…'.
    expect(
      encodeTemplate({
        template: "Total {{ctx.total}} for {{ctx.name or a customer}}",
        previous: null,
        typeOf: totalTypeOf,
      }),
    ).toBe("'Total ' + string(ctx.total) + ' for ' + (has(ctx.name) ? ctx.name : 'a customer')")
    expect(readTemplate("'a' + 'b'")).toBeNull()
    expect(readTemplate("'{{x}} ' + ctx.a")).toBeNull()
    expect(readTemplate("ctx.a + ctx.b")).toBeNull()
    expect(encodeValue({ mode: "template", text: "Hi {{ctx.name}}", previous: undefined })).toBe(
      "'Hi ' + ctx.name",
    )
    expect(encodeValue({ mode: "list", text: "a\n\n b ", previous: undefined })).toBe("['a', 'b']")
    expect(encodeValue({ mode: "unknown", text: "", previous: "ctx.x" })).toBe("UNKNOWN")
  })
})

const collects = (): [string, JsonObject][] =>
  graphFixtures().flatMap((g) =>
    Object.entries(asObject(g.spec.nodes))
      .filter(([, n]) => asObject(n).type === "COLLECT")
      .map(([id, n]): [string, JsonObject] => [`${g.graph_id}.${id}`, asObject(n)]),
  )

describe("COLLECT presets", () => {
  it("shows which preset each stored COLLECT is, or custom", () => {
    const shown = Object.fromEntries(
      collects().map(([where, node]) => {
        const m = matchCollectPreset(node)

        return [where, m ? `${m.preset.id}${m.limit ? `:${m.limit}` : ""}` : "custom"]
      }),
    )

    console.info("COLLECT presets:", shown)
    expect(shown["collect_feedback.ask_note"]).toBe("free_text:1000")
    expect(shown["emergency.ask_place"]).toBe("free_text")
    expect(shown["diagnose_gpu_issue.ask_instance"]).toBe("custom")
    // A limit may be a parameter.
    const amount = applyCollectPreset({
      config: { slot: { name: "budget" } },
      preset: defined(collectPreset("amount"), "collect preset amount"),
      limit: "params.max_budget",
    })

    expect(matchCollectPreset(amount)).toEqual({
      preset: collectPreset("amount"),
      limit: "params.max_budget",
    })
    expect(shown["find_account.ask_id"]).toBe("custom")
  })

  it("applying a stored preset again changes nothing", () => {
    for (const [where, node] of collects()) {
      const m = matchCollectPreset(node)

      if (m)
        expect(
          applyCollectPreset({ config: node, preset: m.preset, limit: m.limit }),
          where,
        ).toEqual(node)
    }
  })

  it("fills the slot and accept, and names the slot from Save as", () => {
    const mobile = applyCollectPreset({
      config: { type: "COLLECT", save_as: "ctx.mobile_number" },
      preset: defined(collectPreset("mobile"), "collect preset mobile"),
    })

    expect(mobile.slot).toEqual({
      name: "mobile_number",
      type: "string",
      extract: "pattern",
      pattern: "\\d{10}",
      validate: "value.matches('^[0-9]{10}$')",
    })
    expect(mobile.accept).toEqual(["text"])
    expect(matchCollectPreset(mobile)?.preset.id).toBe("mobile")

    for (const preset of COLLECT_PRESETS) {
      const applied = applyCollectPreset({
        config: { slot: { name: "x" } },
        preset,
        limit: preset.limitLabel ? "50" : "",
      })

      expect(matchCollectPreset(applied)?.preset.id, preset.id).toBe(preset.id)
    }

    expect(
      asObject(
        applyCollectPreset({
          config: {},
          preset: defined(collectPreset("free_text"), "collect preset free_text"),
          limit: "200",
        }).slot,
      ).validate,
    ).toBe("size(value) > 0 && size(value) <= 200")
    expect(
      applyCollectPreset({
        config: {},
        preset: defined(collectPreset("attachment"), "collect preset attachment"),
      }).accept,
    ).toEqual(["text", "attachment"])
    // The slot name follows Save as while it is empty or still the old suggestion.
    const before = { save_as: "ctx.a", slot: { name: "a" } }

    expect(
      asObject(followSaveAs({ before, after: { ...before, save_as: "ctx.email" } }).slot).name,
    ).toBe("email")
    const named = { save_as: "ctx.a", slot: { name: "contact" } }

    expect(
      asObject(followSaveAs({ before: named, after: { ...named, save_as: "ctx.email" } }).slot)
        .name,
    ).toBe("contact")
    expect(Object.keys(EXTRACT_WORDS)).toEqual(["auto", "pattern", "model", "none"])
  })
})

describe("plainFinding", () => {
  it("reads a test scenario finding in plain words", () => {
    expect(plainFinding("String should have at least 1 character")).toBe("This cannot be empty.")
    expect(plainFinding("Input should be a valid integer")).toBe("This needs a number.")
    expect(plainFinding("scenario E9 expects a reply")).toBe("scenario E9 expects a reply")
  })
})

describe("toggleCode (team reason chips)", () => {
  it("adds a missing code and removes a present one", async () => {
    const { toggleCode } = await import("@/pages/draft/model/values/reason-codes")

    expect(toggleCode(["A"], "B")).toEqual(["A", "B"])
    expect(toggleCode(["A", "B"], "A")).toEqual(["B"])
  })
})
