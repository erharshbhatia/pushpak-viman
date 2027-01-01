/**
 * Names, not ids. Ids generated from names (graph, node, intent, menu button), the
 * node-name seam (`layout.nodes[id].title`), the automatic entry, connectors derived from the
 * tools and types used (over every stored graph), copy that keeps wording (over every stored
 * graph, "emergency" included), Settings renames that follow every reference, and the plain
 * channels, languages, intents and warnings of the Settings page.
 */
import { describe, expect, it } from "vitest"

import {
  isOffered,
  tenantChannels,
  toggleChannel,
  unknownChannels,
} from "@/entities/flow/model/channels"
import {
  connectorsUsed,
  declaredConnectors,
  typeExpressions,
  withDerivedConnectors,
} from "@/entities/flow/model/connectors"
import { entryOf, makeStart, withAutomaticEntry } from "@/entities/flow/model/entry"
import { graphTitle, startedBy } from "@/entities/flow/model/graph-names"
import {
  buttonIdFromLabel,
  graphIdFromName,
  humanize,
  intentIdFromName,
  isMachineId,
  labelOfButton,
  nodeIdFromName,
  slugify,
  uniqueId,
} from "@/entities/flow/model/ids"
import { addIntent, menuLabelOf, renameIntent, withMenuLabel } from "@/entities/flow/model/intents"
import { defaultCopyVersion } from "@/entities/version"
import { TEMPLATES } from "@/features/start-workflow/config/templates"
import { buildFromTemplate } from "@/features/start-workflow/model/build-template"
import {
  duplicateDocument,
  duplicateScenarios,
  intentRenames,
} from "@/features/start-workflow/model/duplicate"
import { blankDocument } from "@/features/start-workflow/model/new-graph"
import { graphStatus } from "@/pages/detail/model/graphStatus"
import { renameSettingsName, type SettingsName } from "@/pages/draft/model/graph/rename"
import { contentWarnings } from "@/pages/draft/model/settings/content-warnings"
import { joinDuration, splitDuration } from "@/pages/draft/model/settings/duration"
import { keyFromText } from "@/pages/draft/model/settings/key-name"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { languageLabel, languagesToAdd, unknownLanguages } from "@/shared/lib/languages"

import { editorCatalogFixture } from "./editorFixtures"
import { graphFixture, graphFixtures } from "./fixtures"
import { listAt, objectAt } from "./support/json"

const editor = editorCatalogFixture()
const connectorCatalog = { tools: editor.tools, types: editor.types }

/** Every string value of a JSON value, with its path. */
function strings(value: JsonValue | undefined, path = ""): [string, string][] {
  if (typeof value === "string") return [[path, value]]

  if (Array.isArray(value)) return value.flatMap((v, i) => strings(v, `${path}[${i}]`))

  if (value !== null && value !== undefined && typeof value === "object") {
    return Object.entries(value).flatMap(([k, v]) => strings(v, path ? `${path}.${k}` : k))
  }

  return []
}

describe("ids from names", () => {
  it("slugs a name into a machine id", () => {
    expect(slugify("Report slow job")).toBe("report_slow_job")
    expect(slugify("  Report slow job / memory issue!  ")).toBe("report_slow_job_memory_issue")
    expect(slugify("Café déjà vu")).toBe("cafe_deja_vu")
    expect(slugify("24h desk")).toBe("n_24h_desk")
    expect(slugify("मशीन बंद है")).toBe("")
    expect(slugify("one two three four five six seven eight nine ten eleven")).toBe(
      "one_two_three_four_five_six_seven_eight",
    )

    for (const name of ["Report slow job", "A", "9 lives", "x".repeat(80)])
      expect(isMachineId(slugify(name))).toBe(true)
  })

  it("makes graph ids unique against the graphs that exist", () => {
    expect(graphIdFromName("Report slow job", [])).toBe("report_slow_job")
    expect(graphIdFromName("Report slow job", ["report_slow_job"])).toBe("report_slow_job_2")
    expect(
      graphIdFromName("Report slow job", new Set(["report_slow_job", "report_slow_job_2"])),
    ).toBe("report_slow_job_3")
    expect(graphIdFromName("मशीन", ["workflow"])).toBe("workflow_2")
    expect(uniqueId("a", [])).toBe("a")
  })

  it("makes intent, node and menu button ids, and reads them back as words", () => {
    expect(intentIdFromName("Report slow job", [])).toBe("REPORT_SLOW_JOB")
    expect(intentIdFromName("Report slow job", ["REPORT_SLOW_JOB"])).toBe("REPORT_SLOW_JOB_2")
    expect(
      nodeIdFromName({
        name: "Ask for the account ID",
        taken: ["ask_for_the_account_id"],
        fallback: "collect",
      }),
    ).toBe("ask_for_the_account_id_2")
    expect(nodeIdFromName({ name: "हाँ", taken: [], fallback: "collect" })).toBe("collect")
    expect(buttonIdFromLabel("Report slow job")).toBe("menu.report_slow_job")
    expect(buttonIdFromLabel("   ")).toBe("")
    expect(labelOfButton("menu.report_slow_job")).toBe("Report slow job")
    expect(humanize("DATA_HALL_EMERGENCY")).toBe("Data hall emergency")
  })

  it("names graphs by title and kinds in words", () => {
    expect(graphTitle({ graph_id: "emergency", title: "Data-hall emergency" })).toBe(
      "Data-hall emergency",
    )
    expect(graphTitle({ graph_id: "report_slow_job", title: "  " })).toBe("Report slow job")
    expect(startedBy("ROOT")).toBe("Customers")
    expect(startedBy("SUBGRAPH")).toBe("Other workflows")
    const published = {
      version: 1,
      status: "PUBLISHED" as const,
      published_at: "",
      published_by: "",
    }
    const base = { kind: "ROOT" as const, active: 1, versions: [published] }

    expect(graphStatus({ ...base, draft_revision: null })).toBe("Live")
    expect(graphStatus({ ...base, active: null, draft_revision: 2 })).toBe(
      "Not live · unpublished changes",
    )
    expect(
      graphStatus({ ...base, kind: "SUBGRAPH" as const, active: null, draft_revision: null }),
    ).toBe("Published")
  })
})

describe("the start is automatic", () => {
  it('stays where the author put it, and follows "Make this the start"', () => {
    const spec: JsonObject = {
      entry: "b",
      nodes: { a: { type: "COMPLETE" }, b: { type: "COMPLETE" } },
    }

    expect(withAutomaticEntry(spec)).toBe(spec)
    expect(entryOf(makeStart(spec, "a"))).toBe("a")
    expect(makeStart(spec, "missing")).toBe(spec)
    expect(entryOf(withAutomaticEntry({ ...spec, entry: "gone" }))).toBe("a")
    expect(withAutomaticEntry({ entry: "gone", nodes: {} })).toEqual({ nodes: {} })
  })
})

describe("connectors are derived from the tools and types used", () => {
  it.each(graphFixtures().map((f) => [f.graph_id, f] as const))(
    "%s: derived equals what the stored graph declares",
    (_id, fixture) => {
      const declared = [...declaredConnectors(fixture.spec)].toSorted()
      const { packages, unknownTool } = connectorsUsed(fixture.spec, connectorCatalog)

      expect(unknownTool).toBe(false)

      // Equal, or a superset where the stored graph declared none it needed.
      if (declared.length > 0) expect(packages).toEqual(declared)
      else expect(packages).toEqual(expect.arrayContaining(declared))

      expect(withDerivedConnectors(fixture.spec, connectorCatalog)).toBe(fixture.spec)
    },
  )

  it("adds the connector of a tool the author picked, and drops one nothing uses", () => {
    const spec: JsonObject = {
      graph: { id: "report_slow_job", connectors: [] },
      nodes: {
        check: {
          type: "FETCH",
          calls: { check: { tool: "accounts.find", input: {}, save_as: "ctx.check" } },
          edges: { next: "done", error: "done", "business_error.NOT_FOUND": "done" },
        },
        done: { type: "COMPLETE" },
      },
    }

    expect(declaredConnectors(withDerivedConnectors(spec, connectorCatalog))).toEqual(["gpucloud"])
    const engineOnly: JsonObject = {
      graph: { id: "x", connectors: ["gpucloud"] },
      nodes: { n: { type: "ACT", tool: "engine.counter.increment" } },
    }

    expect(declaredConnectors(withDerivedConnectors(engineOnly, connectorCatalog))).toEqual([])
  })

  it("counts types from the connector, not edge labels or local types", () => {
    const spec: JsonObject = {
      graph: { id: "x" },
      context: { account: { type: "list<gpucloud.Account>" }, mine: { type: "local.Thing" } },
      nodes: { n: { type: "COMPLETE", edges: { "business_error.NOT_FOUND": "n" } } },
    }

    expect(typeExpressions(spec)).toEqual(["list<gpucloud.Account>", "local.Thing"])
    expect(connectorsUsed(spec, connectorCatalog).packages).toEqual(["gpucloud"])
  })

  it("keeps what was declared when a tool is not in the catalog", () => {
    const spec: JsonObject = {
      graph: { id: "x", connectors: ["other"] },
      nodes: { n: { type: "ACT", tool: "x.y" } },
    }

    expect(declaredConnectors(withDerivedConnectors(spec, connectorCatalog))).toEqual(["other"])
  })
})

/** Strings that are wording: titles, descriptions, responses, intents, queues, everything outside expressions. */
const unchangedOutsideIds = (
  original: JsonObject,
  copy: JsonObject,
  fromId: string,
  toId: string,
) => {
  const before = new Map(strings({ ...original, graph: null, intents: null }))
  const after = new Map(strings({ ...copy, graph: null, intents: null }))

  expect([...after.keys()]).toEqual([...before.keys()])

  for (const [path, text] of before) {
    const expected = text
      .replaceAll(`'${fromId}.`, `'${toId}.`)
      .replaceAll(`"${fromId}.`, `"${toId}.`)

    expect(after.get(path), path).toBe(
      path.startsWith("nodes.") || path.startsWith("policies.") ? expected : text,
    )
  }
}

describe("copy keeps every word and starts its intents fresh", () => {
  it.each(graphFixtures().map((f) => [f.graph_id, f] as const))("%s", (fromId, fixture) => {
    const toId = `copy_of_${fromId}`
    const copy = duplicateDocument({
      document: fixture.spec,
      fromId,
      toId,
      naming: { title: "My copy" },
    })

    expect(asObject(copy.graph)).toMatchObject({
      id: toId,
      version: 1,
      title: "My copy",
      kind: fixture.kind,
    })
    expect(asObject(copy.graph).description).toEqual(asObject(fixture.spec.graph).description)
    unchangedOutsideIds(fixture.spec, copy, fromId, toId)
    expect(Object.keys(asObject(copy.nodes))).toEqual(Object.keys(asObject(fixture.spec.nodes)))
    const before = (Array.isArray(fixture.spec.intents) ? fixture.spec.intents : []).map(
      (i) => asObject(i).id,
    )
    const after = (Array.isArray(copy.intents) ? copy.intents : []).map((i) => asObject(i))

    expect(after).toHaveLength(before.length)

    for (const intent of after) {
      expect(before).not.toContain(intent.id)
      expect(intent.buttons).toEqual([])
    }

    expect(fixture.spec).toEqual(graphFixture(fromId).spec)
  })

  it("emergency: wording, queue and title stay; only the header and intents change", () => {
    const original = graphFixture("emergency").spec
    const copy = duplicateDocument({
      document: original,
      fromId: "emergency",
      toId: "emergency_copy",
      naming: {
        title: "Emergency copy",
      },
    })
    const text = JSON.stringify(copy)

    expect(text).not.toContain("emergency_copy team")
    expect(text).toContain("The site safety team is being called right now")
    expect(text).toContain("'emergency button'")
    expect(text).not.toContain("menu.emergency_copy")
    const handoff = Object.values(asObject(copy.nodes))
      .map(asObject)
      .find((n) => n.type === "HANDOFF")

    expect(handoff?.queue).toBe("site_safety")
    // The copy keeps the original's real phrases, never its own name.
    const originalExamples = asObject(
      asObject(listAt(original.intents, "original.intents")[0]).examples,
    )

    expect(copy.intents).toEqual([
      {
        id: "EMERGENCY_COPY",
        description: "Emergency copy",
        examples: originalExamples,
        buttons: [],
      },
    ])
    expect(
      JSON.stringify(asObject(listAt(copy.intents, "copy.intents")[0]).examples),
    ).not.toContain("Emergency copy")
  })

  it("restart_instance: counter namespaces follow the new id", () => {
    // The stored counter has a name of its own; here it is named after the graph.
    const document = objectAt(
      JSON.parse(
        JSON.stringify(graphFixture("restart_instance").spec).replaceAll(
          "'instance.restarts'",
          "'restart_instance.failures'",
        ),
      ),
      "document",
    )
    const copy = duplicateDocument({
      document,
      fromId: "restart_instance",
      toId: "restart_again",
      naming: {
        title: "Restart again",
      },
    })
    const text = JSON.stringify(copy.nodes)

    expect(text).toContain("'restart_again.failures'")
    expect(text).not.toContain("'restart_instance.failures'")
  })

  it("scenarios: only values naming the graph or its intents change", () => {
    const original: JsonObject = { graph: { id: "report" }, intents: [{ id: "REPORT_REQUEST" }] }
    const copy = duplicateDocument({
      document: original,
      fromId: "report",
      toId: "issue",
      naming: { title: "Issue" },
    })
    const scenarios: JsonValue[] = [
      {
        title: "starts report",
        script: [
          { expect: { binding: { act: "RESUME", target: "report" }, intent: "REPORT_REQUEST" } },
        ],
        root: "report@1",
      },
    ]

    expect(
      duplicateScenarios({
        scenarios,
        fromId: "report",
        toId: "issue",
        intents: intentRenames({ original, copy }),
      }),
    ).toEqual([
      {
        title: "starts report",
        script: [{ expect: { binding: { act: "RESUME", target: "issue" }, intent: "ISSUE" } }],
        root: "issue@1",
      },
    ])
  })
})

/** Every `<root>.<name>` path start in the document's text and node keys. */
const mentions = (spec: JsonObject, root: string, name: string): number => {
  const pattern = new RegExp(`(?<![A-Za-z0-9_.])${root}\\.${name}(?![A-Za-z0-9_])`)
  const keys = Object.values(asObject(spec.nodes)).flatMap((n) =>
    Object.keys(asObject(asObject(n).set)),
  )

  return [...strings(spec).map(([, t]) => t), ...keys].filter((t) => pattern.test(t)).length
}

describe("renaming in Settings follows every reference", () => {
  it("a context slot: every ctx.<slot> in expressions, templates, evidence and SET targets", () => {
    const spec = graphFixture("diagnose_gpu_issue").spec

    expect(mentions(spec, "ctx", "incident")).toBeGreaterThan(0)
    const renamed = renameSettingsName({
      spec,
      kind: "context",
      from: "incident",
      to: "known_problem",
    })

    expect(mentions(renamed, "ctx", "incident")).toBe(0)
    expect(mentions(renamed, "ctx", "known_problem")).toBe(mentions(spec, "ctx", "incident"))
    expect(Object.keys(asObject(renamed.context))).toEqual(
      Object.keys(asObject(spec.context)).map((k) => (k === "incident" ? "known_problem" : k)),
    )
    // Slots whose names start the same are left alone.
    expect(mentions(renamed, "ctx", "incidents")).toBe(mentions(spec, "ctx", "incidents"))
  })

  it("a param, a local type, a policy, a prompt", () => {
    const restart = graphFixture("restart_instance").spec
    const params = renameSettingsName({
      spec: restart,
      kind: "params",
      from: "max_rechecks",
      to: "recheck_limit",
    })

    expect(mentions(params, "params", "max_rechecks")).toBe(0)
    expect(mentions(params, "params", "recheck_limit")).toBe(
      mentions(restart, "params", "max_rechecks"),
    )

    const types = renameSettingsName({
      spec: restart,
      kind: "types",
      from: "Cooldown",
      to: "Rest",
    })

    expect(JSON.stringify(types)).not.toContain("local.Cooldown")
    expect(JSON.stringify(types)).toContain("local.Rest")

    const policies = renameSettingsName({
      spec: restart,
      kind: "policies",
      from: "cooldown",
      to: "cooldown_rules",
    })
    const deciders = Object.values(asObject(policies.nodes))
      .map(asObject)
      .filter((n) => n.type === "DECIDE")

    expect(deciders.length).toBeGreaterThan(0)

    for (const node of deciders) expect(node.policy).not.toBe("cooldown")

    const diagnose = graphFixture("diagnose_gpu_issue").spec
    const prompts = renameSettingsName({
      spec: diagnose,
      kind: "prompts",
      from: "read_symptom",
      to: "understand_symptom",
    })
    const extracts = Object.values(asObject(prompts.nodes))
      .map(asObject)
      .filter((n) => n.type === "EXTRACT")

    expect(extracts.some((n) => n.prompt === "understand_symptom")).toBe(true)
    expect(extracts.some((n) => n.prompt === "read_symptom")).toBe(false)
  })

  it("a response, wherever a node names it", () => {
    for (const fixture of graphFixtures()) {
      const responses = Object.keys(asObject(fixture.spec.responses))
      const name = responses[0]

      if (!name) continue

      const renamed = renameSettingsName({
        spec: fixture.spec,
        kind: "responses",
        from: name,
        to: `${name}_renamed`,
      })
      const refs = (spec: JsonObject, ref: string) =>
        // Edge targets are node ids that may share the name; they are not response references.
        strings(spec.nodes).filter(
          ([path, text]) => text === ref && !/\.edges\.|\.(description|queue|tool)$/.test(path),
        ).length

      expect(refs(renamed, name), fixture.graph_id).toBe(0)
      expect(refs(renamed, `${name}_renamed`)).toBe(refs(fixture.spec, name))
    }
  })

  it("refuses a clash or an empty name", () => {
    const spec = graphFixture("restart_instance").spec

    for (const kind of ["context", "params"] satisfies SettingsName[]) {
      const [firstName, secondName] = Object.keys(asObject(spec[kind]))
      const from = defined(firstName, `first ${kind} name`)
      const taken = defined(secondName, `second ${kind} name`)

      expect(renameSettingsName({ spec, kind, from, to: taken })).toBe(spec)
      expect(renameSettingsName({ spec, kind, from, to: "" })).toBe(spec)
    }

    expect(keyFromText(" customer ref ")).toBe("customer_ref")
  })
})

describe("Settings in plain words", () => {
  it("channels default to all, never offer CLI, and flag unknown names", () => {
    expect(tenantChannels(["web", "whatsapp", "cli"])).toEqual(["WEB", "WHATSAPP"])
    expect(tenantChannels(undefined)).toEqual(["WEB", "WHATSAPP"])
    const all = ["WEB", "WHATSAPP"]

    expect(isOffered([], "WEB")).toBe(true)
    expect(toggleChannel({ declared: [], all, channel: "WEB", on: false })).toEqual(["WHATSAPP"])
    expect(toggleChannel({ declared: ["WHATSAPP"], all, channel: "WEB", on: true })).toEqual([])
    expect(toggleChannel({ declared: ["WHATSAPP"], all, channel: "WHATSAPP", on: false })).toEqual([
      "WHATSAPP",
    ])
    expect(unknownChannels({ declared: ["WhatsApp", "Chatbot", "cli"], known: all })).toEqual([
      "Chatbot",
    ])
  })

  it("languages are picked by name and stored by code", () => {
    expect(languagesToAdd(["en"]).map((l) => l.code)).toEqual(["hi", "bn"])
    expect(languageLabel("hi")).toBe("हिन्दी (Hindi)")
    expect(languageLabel("en")).toBe("English")
    expect(unknownLanguages(["en", "en_2", "Hindi", "bn"])).toEqual(["en_2", "Hindi"])
  })

  it("an intent id follows its name until someone chose it", () => {
    const fresh = addIntent([], "Report slow job")

    expect(asObject(fresh[0]).id).toBe("REPORT_SLOW_JOB")
    const named = renameIntent({ intents: fresh, index: 0, name: "No GPU in sight" })

    expect(asObject(named[0])).toMatchObject({
      id: "NO_GPU_IN_SIGHT",
      description: "No GPU in sight",
    })
    const chosen = renameIntent({
      intents: [{ id: "DATA_HALL_EMERGENCY", description: "Sparks" }],
      index: 0,
      name: "Sparks or smoke",
    })

    expect(asObject(chosen[0]).id).toBe("DATA_HALL_EMERGENCY")
    const spaced = renameIntent({
      intents: [{ id: "Report slow job", description: "" }],
      index: 0,
      name: "Report slow job",
    })

    expect(asObject(spaced[0]).id).toBe("REPORT_SLOW_JOB")
    const menu = withMenuLabel({ id: "X", buttons: [] }, "Report slow job / memory issue")

    expect(menu.buttons).toEqual(["menu.report_slow_job_memory_issue"])
    expect(menuLabelOf(menu)).toBe("Report slow job / memory issue") // as typed
    expect(withMenuLabel(menu, "").buttons).toEqual([])
  })

  it("warns in words about content that would not work", () => {
    const spec: JsonObject = {
      intents: [
        { id: "Report slow job", description: "", examples: { en: [], Hindi: ["machine band"] } },
        { id: "NEW_INTENT", description: "Fine", examples: {}, buttons: [] },
      ],
      requires: { channels: ["WHATSAPP", "Chatbot"] },
      responses: {
        ai: { mode: "LLM_PHRASED", text: null, fallback: null, instructions: null },
        blank: { mode: "TEMPLATE", text: { en: { default: "" } } },
        ok: { mode: "TEMPLATE", text: { en_2: { default: "Hi" } } },
      },
    }
    const messages = contentWarnings(spec, ["WEB", "WHATSAPP"]).map((w) => w.message)

    expect(messages).toEqual([
      "Way to start 1 has no name: say what the customer wants.",
      'Way to start 1 has an id with spaces or other characters ("Report slow job"); give it a name and it is fixed.',
      'Way to start 1: "Hindi" is not a language; pick one from the list.',
      '"Fine" has nothing customers might say and is not on the menu.',
      '"Chatbot" is not one of your channels, so customers there never reach this workflow.',
      'The AI-worded message "Ai" is empty: the customer would get nothing.',
      'The message "Blank" is empty.',
      'The message "Ok": "en_2" is not a language.',
    ])
    expect(contentWarnings(graphFixture("emergency").spec, ["WEB", "WHATSAPP"])).toEqual([])
  })

  it("a wait is a number and a unit", () => {
    expect(splitDuration("24h")).toEqual({ amount: 24, unit: "hours" })
    expect(splitDuration("2d")).toEqual({ amount: 2, unit: "days" })
    expect(splitDuration("1h30m")).toEqual({ amount: 90, unit: "minutes" })
    expect(splitDuration("1 day")).toBeNull()
    expect(joinDuration(3, "days")).toBe("3d")
  })
})

const skeleton = (kind: string): JsonObject => ({
  graph: { id: "report_slow_job", version: 1, kind, title: "Report slow job" },
  entry: "reply",
  nodes: { reply: { type: "RESPOND", message: "reply" } },
  responses: { reply: { mode: "TEMPLATE", text: { en: { default: "x" } } } },
})

describe("a new workflow from its name", () => {
  it("starts blank: no nodes, no entry, the name as title and no phrase made from it", () => {
    const doc = blankDocument({
      skeleton: skeleton("ROOT"),
      about: {
        name: "Report slow job",
        description: "Jobs crawl",
      },
    })

    expect(doc).toEqual({
      graph: {
        id: "report_slow_job",
        version: 1,
        kind: "ROOT",
        title: "Report slow job",
        description: "Jobs crawl",
      },
      intents: [
        {
          id: "REPORT_SLOW_JOB",
          description: "Report slow job",
          examples: { en: [] },
          buttons: [],
        },
      ],
      defaults: { prompt_ttl: "24h" },
      nodes: {},
    })
    expect(
      blankDocument({ skeleton: skeleton("SUBGRAPH"), about: { name: "Find account" } }),
    ).toMatchObject({
      interface: { outcomes: [] },
      nodes: {},
    })
  })

  it("a template takes the name as title, never one made from the id", () => {
    for (const template of TEMPLATES) {
      const doc = buildFromTemplate({
        template,
        graphId: "report_slow_job_2",
        kind: "ROOT",
        about: {
          name: "Report slow job",
        },
      })

      expect(asObject(doc.graph).title).toBe("Report slow job")
      expect(objectAt(listAt(doc.intents, "doc.intents")[0], "doc.intents[0]")).toBeDefined()
      expect(doc.intents).toEqual([
        {
          id: "REPORT_SLOW_JOB",
          description: "Report slow job",
          examples: { en: [] },
          buttons: [],
        },
      ])
    }
  })

  it("a copy takes the live version by default", () => {
    const graph = {
      graph_id: "g",
      kind: "ROOT" as const,
      title: "G",
      versions: [1, 2, 3].map((version) => ({
        version,
        status: "PUBLISHED" as const,
        published_at: "",
        published_by: "",
      })),
      active: 2,
      draft_revision: 4,
    }

    expect(defaultCopyVersion(graph)).toBe("2")
    expect(defaultCopyVersion({ ...graph, active: null })).toBe("3")
    expect(defaultCopyVersion({ ...graph, active: null, versions: [] })).toBe("draft")
  })
})
