import { readdirSync, readFileSync, statSync } from "node:fs"
import { fileURLToPath } from "node:url"

import { describe, expect, it } from "vitest"
import YAML from "yaml"

import { NODE_TYPES } from "@/entities/flow/model/node-types"
import { SECTIONS, type SectionKey } from "@/entities/flow/model/sections"
import { EXPLANATIONS } from "@/entities/release/model/refusals"
import {
  COMMON_NODE_KEYS,
  edgeAnchor,
  helpHref,
  helpRef,
  nodeTopic,
  sectionTopic,
  TOPICS,
} from "@/features/help/lib/refs"
import {
  hasSchemaField,
  nodeFieldMeta,
  sectionFieldMeta,
  sectionItemDef,
} from "@/features/help/lib/schema-meta"
import { blockTexts, linksOf, parseInline } from "@/features/help/lib/text"
import { childrenOf, findTopic, HELP_TOPICS, resolveRef } from "@/features/help/model/content"
import { FILTER_HELP, FUNCTION_HELP } from "@/features/help/model/content/expressions"
import { NODE_HELP } from "@/features/help/model/content/nodes"
import { VALIDATION_CODES } from "@/features/help/model/content/reference"
import {
  NESTED_DEFS,
  SECTION_DEFS,
  sectionFieldNames,
} from "@/features/help/model/content/sections"
import type { Block, HelpRef } from "@/features/help/model/types"
import type { FieldDef } from "@/pages/draft/model/editors/types"
import { NODE_EDITORS } from "@/pages/draft/ui/editors/registry"
import { buildIndex, search } from "@/pages/help/model/search"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import { defined } from "@/shared/lib/defined"
/**
 * The in-app help stays true to the engine and to the app:
 * - every node type of the engine's catalog (tests/fixtures/catalog.json) has a guide topic,
 *   every field of its schema an entry, every edge label a "when it fires" entry;
 * - every validation code the engine and the scenario checker can emit (read from their
 *   source) has an entry, and the guide names no code they lack;
 * - every graph section's schema fields (tests/fixtures/help-catalog.json, `graph-schema`)
 *   have entries; every catalog function and filter of the engine is explained;
 * - every "?" the app builds lands on an entry: node editor fields (from the editor registry)
 *   and the literal refs in the source;
 * - examples are excerpts of the stored graphs; links resolve; no retired words or words of one business.
 */
import { isOneOf, lookup } from "@/shared/lib/guards"
import type { JsonValue } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, engineCodes, graphFixture } from "./fixtures"
import { schemaAt } from "./support/catalog-readers"
import { jsonAt, listAt, objectAt, readJsonFile, textAt } from "./support/json"

const src = fileURLToPath(new URL("../../src/", import.meta.url))
const catalog = catalogFixture()
const editorCatalog = editorCatalogFixture()
const helpCatalogFile = objectAt(
  readJsonFile(fileURLToPath(new URL("../fixtures/help-catalog.json", import.meta.url))),
  "help-catalog.json",
)
const helpCatalog: { graphSchema: PydanticSchema; filters: string[] } = {
  graphSchema: schemaAt(helpCatalogFile.graphSchema, "help-catalog.json graphSchema"),
  filters: listAt(helpCatalogFile.filters, "help-catalog.json filters").map((f, i) =>
    textAt(f, `help-catalog.json filters[${i}]`),
  ),
}

function sectionKey(section: string): SectionKey {
  if (!isOneOf(SECTIONS, section)) throw new Error(`${section} is not a section`)

  return section
}

function filesUnder(dir: string, ext: RegExp): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = `${dir}/${name}`

    if (statSync(path).isDirectory()) return name === "__pycache__" ? [] : filesUnder(path, ext)

    return ext.test(name) ? [path] : []
  })
}

function exact(ref: HelpRef): boolean {
  const found = resolveRef(ref)

  return Boolean(found?.exact && (ref.anchor === undefined || found.entry))
}

describe("help registry", () => {
  it("has unique topic ids and unique anchors per topic", () => {
    const ids = HELP_TOPICS.map((t) => t.id)

    expect(new Set(ids).size).toBe(ids.length)

    for (const topic of HELP_TOPICS) {
      const anchors = topic.entries.map((e) => e.anchor)
      const dupes = anchors.filter((a, i) => anchors.indexOf(a) !== i)

      expect(dupes, `duplicate anchors in ${topic.id}`).toEqual([])
    }
  })

  it("builds deep links", () => {
    expect(helpHref(helpRef.section({ section: "context", field: "source" }))).toBe(
      "/help/section-context#source",
    )
    expect(helpHref(helpRef.node({ type: "WAIT_EVENT" }))).toBe("/help/node-wait-event")
    expect(
      helpRef.nodeField({ type: "FETCH", base: ["calls", "usage_now"], path: ["tool"] }),
    ).toEqual({
      topic: "node-fetch",
      anchor: "calls.tool",
    })
    expect(helpRef.nodeField({ type: "ACT", base: [], path: ["timeout"] })).toEqual({
      topic: "nodes",
      anchor: "timeout",
    })
  })

  it("falls back sensibly", () => {
    expect(
      resolveRef(helpRef.edgeLabel({ type: "SUBGRAPH", label: "IDENTIFIED" }))?.entry?.anchor,
    ).toBe("edges")
    expect(resolveRef(helpRef.edgeLabel({ type: "COLLECT", label: "error" }))).toMatchObject({
      topic: { id: "edges" },
      entry: { anchor: "label.error" },
    })
    expect(resolveRef({ topic: "node-fetch", anchor: "calls.nothing" })?.entry?.anchor).toBe(
      "calls",
    )
    expect(resolveRef({ topic: "nope" })).toBeNull()
    expect(
      childrenOf(defined(findTopic("section-context"), "topic section-context"), "field-list").map(
        (e) => e.anchor,
      ),
    ).toEqual(["type", "source", "freshness", "pii", "pattern", "describe"])
  })
})

describe("node types (catalog fixture)", () => {
  it("covers exactly the catalog types", () => {
    expect(catalog.nodeTypes.map((t) => t.type).toSorted()).toEqual([...NODE_TYPES].toSorted())
  })

  it.each(catalog.nodeTypes.map((t) => t.type))(
    "%s has a topic, every schema field and edge label",
    (type) => {
      const topic = findTopic(nodeTopic(type))

      expect(topic, `no guide topic for node type ${type}`).toBeDefined()
      expect(type in NODE_HELP, `no NODE_HELP for ${type}`).toBe(true)

      if (!isOneOf(NODE_TYPES, type)) throw new Error(`${type} is not a node type`)

      const help = NODE_HELP[type]
      const schema = defined(catalog.schemas[type], `catalog schema ${type}`)

      for (const field of Object.keys(schema.properties ?? {}).filter(
        (f) => !COMMON_NODE_KEYS.has(f),
      ))
        expect(
          exact(helpRef.node({ type, anchor: field })),
          `${type}.${field} has no guide entry`,
        ).toBe(true)

      for (const name of Object.keys(help.fields))
        expect(
          hasSchemaField(schema, name.split(".")),
          `${type}: guide field ${name} is not in the schema`,
        ).toBe(true)

      const info = defined(
        catalog.nodeTypes.find((t) => t.type === type),
        `catalog node type ${type}`,
      )

      for (const label of [...info.required_edges, ...info.optional_edges])
        expect(
          exact(helpRef.node({ type, anchor: edgeAnchor(label) })),
          `${type} edge ${label} has no entry`,
        ).toBe(true)

      for (const prefix of info.optional_edge_prefixes)
        expect(
          exact(helpRef.node({ type, anchor: edgeAnchor(`${prefix}X`) })),
          `${type} edge prefix ${prefix}`,
        ).toBe(true)

      for (const label of info.common_edges)
        expect(
          exact(helpRef.topic({ topic: TOPICS.edges, anchor: `label.${label}` })),
          `common edge ${label}`,
        ).toBe(true)
    },
  )

  it("reads schema metadata for documented fields", () => {
    expect(nodeFieldMeta(catalog.schemas.COLLECT, ["slot", "extract"])).toMatchObject({
      default: "auto",
      options: ["auto", "pattern", "model", "none"],
    })
    expect(nodeFieldMeta(catalog.schemas.FETCH, ["calls", "tool"])?.required).toBe(true)
    expect(nodeFieldMeta(catalog.schemas.CHOOSE, ["extra_options", "id"])).not.toBeNull()
  })

  it('every node editor field has a "?" that lands on an entry', () => {
    const missing: string[] = []
    const walk = (type: string, fields: readonly FieldDef[], base: (string | number)[]) => {
      for (const field of fields) {
        const ref = helpRef.nodeField({ type, base, path: field.path })

        if (!exact(ref)) missing.push(`${type}: ${ref.topic}#${ref.anchor}`)

        if (field.kind === "object" || field.kind === "objectMap" || field.kind === "objectList")
          walk(
            type,
            field.fields,
            base.length > 0 ? base : [defined(field.path[0], "first field path segment")],
          )
      }
    }

    for (const type of NODE_TYPES) walk(type, NODE_EDITORS[type].fields, [])

    for (const common of ["description", "timeout", "guard"])
      if (!exact(helpRef.nodeField({ type: "ACT", base: [], path: [common] }))) missing.push(common)

    expect(missing).toEqual([])
  })
})

describe("validation codes (engine source, via build:fixtures)", () => {
  // Every code a diagnostic of the engine (graph validator, builder) or the scenario checker can carry.
  const codes = engineCodes().validation

  it("finds the engine codes", () => {
    expect(codes).toContain("V001")
    expect(codes).toContain("V018")
    expect(codes).toContain("B003")
    expect(codes).toContain("SCENARIO")
  })

  it.each(codes)("explains %s", (code) => {
    const help = defined(lookup(VALIDATION_CODES, code), `guide entry for validation code ${code}`)

    expect(help.meaning.length).toBeGreaterThan(20)
    expect(help.fix.length).toBeGreaterThan(5)
    expect(exact(helpRef.code(code))).toBe(true)
  })

  it("names no code the engine lacks", () => {
    expect(Object.keys(VALIDATION_CODES).filter((c) => !codes.includes(c))).toEqual([])
  })

  it("every refusal and problem code the Publish tab explains has an entry", () => {
    for (const code of Object.keys(EXPLANATIONS))
      expect(exact(helpRef.refusal(code)), code).toBe(true)
  })
})

describe("graph sections (graph-schema fixture)", () => {
  const schema = helpCatalog.graphSchema

  it.each(SECTIONS.filter((s) => SECTION_DEFS[s] !== null))(
    "%s: every schema field has an entry",
    (section) => {
      const def = defined(SECTION_DEFS[section], `section definition of ${section}`)

      if (section !== "graph") expect(sectionItemDef(schema, section)).toBe(def)
      else expect(schema.properties?.graph?.$ref).toBe(`#/$defs/${def}`)

      const documented = sectionFieldNames(section)

      for (const field of Object.keys(schema.$defs?.[def]?.properties ?? {}))
        expect(documented, `${section}.${field} has no guide entry`).toContain(field)

      for (const name of documented) {
        const [head, child] = name.split(".")

        if (child === undefined) {
          if ((section === "graph" && head === "entry") || !schema.$defs?.[def]?.properties)
            continue

          expect(
            sectionFieldMeta({ schema, def, field: defined(head, "field name") }),
            `${section}.${head} is not in ${def}`,
          ).not.toBeNull()
        } else {
          const nested = NESTED_DEFS[section]?.[defined(head, "field name")]

          expect(nested, `${section}.${name}: no nested definition`).toBeDefined()
          expect(
            sectionFieldMeta({
              schema,
              def: defined(nested, `nested definition of ${section}.${name}`),
              field: child,
            }),
            `${section}.${name} is not in ${nested}`,
          ).not.toBeNull()
        }
      }
    },
  )

  it("every section has a topic", () => {
    for (const section of SECTIONS) expect(findTopic(sectionTopic(section)), section).toBeDefined()
  })

  it("nested definitions are complete", () => {
    for (const [section, nested] of Object.entries(NESTED_DEFS))
      for (const [head, def] of Object.entries(nested))
        for (const field of Object.keys(schema.$defs?.[def]?.properties ?? {}))
          expect(sectionFieldNames(sectionKey(section)), `${section}.${head}.${field}`).toContain(
            `${head}.${field}`,
          )
  })
})

describe("functions and filters (catalog fixtures)", () => {
  it("explains every engine CEL function", () => {
    const engine = editorCatalog.functions.filter((f) => !f.namespace).map((f) => f.name)

    expect(engine.length).toBeGreaterThan(5)
    expect(engine.filter((name) => !lookup(FUNCTION_HELP, name))).toEqual([])
  })

  it("explains every template filter", () => {
    expect(helpCatalog.filters.filter((name) => !lookup(FILTER_HELP, name))).toEqual([])
  })
})

describe('every "?" in the source lands on an entry', () => {
  // The guide's own text and renderer name entries by other means; every other file is read.
  const guide = /\/(pages\/help\/|features\/help\/(lib|model)\/|features\/help\/ui\/render\.tsx$)/
  const sources = filesUnder(src, /\.tsx?$/).filter((f) => !guide.test(f))
  const text = sources.map((f) => readFileSync(f, "utf8")).join("\n")

  it("helpRef.section({ section: … }) literals", () => {
    const refs = [
      ...text.matchAll(
        /helpRef\.section\(\{\s*section: ["']([a-z_]+)["'](?:,\s*field: ["']([a-z_.]+)["'])?,?\s*\}\)/g,
      ),
    ]

    expect(refs.length).toBeGreaterThan(30)

    for (const [, section, field] of refs)
      expect(
        exact(helpRef.section({ section: defined(section, "section name"), field })),
        `${section}#${field}`,
      ).toBe(true)
  })

  it("helpRef.topic({ topic: TOPICS.… }) and helpRef.node({ type, anchor: … }) literals", () => {
    const topics = [
      ...text.matchAll(
        /helpRef\.topic\(\{\s*topic: TOPICS\.([a-z]+)(?:,\s*anchor: ["']([a-z.-]+)["'])?,?\s*\}\)/g,
      ),
    ]

    expect(topics.length).toBeGreaterThan(8)

    for (const [, key, anchor] of topics) {
      const topicIds: Readonly<Record<string, string>> = TOPICS
      const id = key === undefined ? undefined : topicIds[key]

      if (id === undefined) throw new Error(`no TOPICS.${key}`)

      expect(exact(helpRef.topic({ topic: id, anchor })), `${id}#${anchor}`).toBe(true)
    }

    for (const type of NODE_TYPES)
      for (const anchor of ["fields", "edges"])
        expect(exact(helpRef.node({ type, anchor }))).toBe(true)
  })
})

/** Is `example` contained in `actual` (objects: every key; lists: item by item, a prefix)? Nulls count as absent. */
function subset(example: JsonValue | undefined, actual: JsonValue | undefined): boolean {
  if (Array.isArray(example))
    return (
      Array.isArray(actual) &&
      example.length <= actual.length &&
      example.every((e, i) => subset(e, actual[i]))
    )

  if (example && typeof example === "object") {
    if (!actual || typeof actual !== "object" || Array.isArray(actual)) return false

    return Object.entries(example).every(([k, v]) => subset(v, actual[k]))
  }

  return (
    example === actual ||
    (typeof example === "number" && typeof actual === "string" && String(example) === actual)
  )
}

function allBlocks(): { topic: string; block: Block }[] {
  return HELP_TOPICS.flatMap((t) =>
    t.entries.flatMap((e) => e.blocks.map((block) => ({ topic: t.id, block }))),
  )
}

describe("content", () => {
  const examples = allBlocks().filter((b) => b.block.kind === "example")

  it("examples are excerpts of the stored graphs", () => {
    expect(examples.length).toBeGreaterThan(25)

    for (const { topic, block } of examples) {
      if (block.kind !== "example") continue

      const [graphId, version] = block.graph.split("@")
      const fixture = graphFixture(defined(graphId, `graph id in ${block.graph}`))

      expect(String(fixture.version)).toBe(version)
      let actual: JsonValue | undefined = fixture.spec

      for (const key of block.path)
        actual =
          actual && typeof actual === "object" && !Array.isArray(actual) ? actual[key] : undefined

      const parsed = jsonAt(YAML.parse(block.yaml), "yaml block")

      expect(
        subset(parsed, actual),
        `${topic}: example from ${block.graph} at ${block.path.join(".")}`,
      ).toBe(true)
    }
  })

  it("every link and every mistake code resolves", () => {
    for (const topic of HELP_TOPICS) {
      for (const ref of linksOf(topic))
        expect(exact(ref), `${topic.id} links to ${ref.topic}#${ref.anchor}`).toBe(true)
    }

    for (const { topic, block } of allBlocks())
      if (block.kind === "mistakes")
        for (const m of block.items)
          if (m.code) expect(lookup(VALIDATION_CODES, m.code), `${topic}: ${m.code}`).toBeDefined()
  })

  it("uses no retired vocabulary and no words of one business outside stored-graph examples", () => {
    const retired =
      /\b(packs?|steps?|executions?|transitions?|journeys?|subflows?|interpreters?)\b/i
    const retiredCall = /\bCALL\b/
    const domain = /\b(bills?|billing|payments?|tariffs?|invoices?)\b/i
    const found: string[] = []

    for (const topic of HELP_TOPICS) {
      const texts = [
        topic.title,
        topic.summary,
        ...topic.entries.flatMap((e) => [
          e.title,
          ...(e.keywords ?? []),
          ...e.blocks.flatMap((b) =>
            b.kind === "example" ? (b.note ? [b.note] : []) : blockTexts(b),
          ),
        ]),
      ]

      for (const t of texts) {
        const words = parseInline(t)
          .map((s) => s.text)
          .join(" ")
        const hit = retired.exec(words) ?? retiredCall.exec(words) ?? domain.exec(words)

        if (hit) found.push(`${topic.id}: "${hit[0]}" in "${words.slice(0, 80)}"`)
      }
    }

    expect(found).toEqual([])
  })

  it("search finds entries by title, keyword and code", () => {
    const index = buildIndex(HELP_TOPICS)

    expect(search({ index, query: "V010" })[0]?.ref).toEqual({
      topic: "validation",
      anchor: "V010",
    })
    expect(
      search({ index, query: "freshness" }).map((h) => `${h.ref.topic}#${h.ref.anchor}`),
    ).toContain("concepts#freshness")
    expect(search({ index, query: "idempotency_key" })[0]?.ref).toEqual({
      topic: "node-act",
      anchor: "idempotency_key",
    })
    expect(search({ index, query: "zzz-nothing" })).toEqual([])
  })
})
