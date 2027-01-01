/**
 * API coverage: the client covers every `/v1/builder` operation.
 *
 * 1. Every operation in the committed OpenAPI types (src/shared/api/builder/schema.d.ts) has
 *    exactly one typed client function, and every client function names a real operation.
 * 2. Every client function is called from the UI (src/ outside the transport in
 *    src/shared/api/builder/, whose queries.ts does count; callers go through `api.<function>(`,
 *    the `useApi()` convention).
 */
import { readdirSync, readFileSync, statSync } from "node:fs"
import { join } from "node:path"
import { fileURLToPath } from "node:url"

import { describe, expect, it } from "vitest"

import { createBuilderApi } from "@/shared/api/builder/client"
import { createHttp } from "@/shared/api/builder/http"
import { API_OPERATIONS, type ClientFunction } from "@/shared/api/builder/operations"

const src = fileURLToPath(new URL("../src/", import.meta.url))
const METHODS = new Set(["get", "put", "post", "delete", "patch"])

/** `METHOD /path` for every operation in the generated `paths` interface. */
function openApiOperations(): string[] {
  const text = readFileSync(join(src, "shared/api/builder/schema.d.ts"), "utf8")
  const body = text.slice(
    text.indexOf("export interface paths {"),
    text.indexOf("export type webhooks"),
  )
  const ops: string[] = []
  let path: string | null = null

  for (const line of body.split("\n")) {
    const opened = /^ {4}"(\/[^"]+)": \{$/.exec(line)

    if (opened) path = opened[1] ?? null

    const verb = /^ {8}(\w+): operations\[/.exec(line)?.[1]

    if (path && verb && METHODS.has(verb)) ops.push(`${verb.toUpperCase()} ${path}`)
  }

  return ops.toSorted()
}

const builderApi = join(src, "shared/api/builder")
/** The files of the builder API that call it like a page does: the shared query factories. */
const builderQueries = new Set([
  join(builderApi, "queries.ts"),
  join(builderApi, "preview-queries.ts"),
])

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name)

    if (statSync(full).isDirectory()) return full === join(src, "api") ? [] : sourceFiles(full)

    if (dir === builderApi && !builderQueries.has(full)) return []

    return /\.(ts|tsx)$/.test(name) ? [full] : []
  })
}

const isClientFunction = (name: string): name is ClientFunction =>
  Object.hasOwn(API_OPERATIONS, name)
const entries = Object.entries(API_OPERATIONS).flatMap(([name, op]) =>
  isClientFunction(name) ? [[name, op] as const] : [],
)

describe("every /v1/builder operation has a client function", () => {
  const operations = openApiOperations()

  it("finds the 64 operations in the committed types", () => {
    expect(operations).toHaveLength(64)
  })

  it("maps each operation to exactly one client function", () => {
    const mapped = entries.map(([, op]) => op).toSorted()

    expect(mapped).toEqual(operations)
  })

  it("lists every client function and nothing else", () => {
    const client = createBuilderApi(
      createHttp("/v1/builder", () => Promise.reject(new Error("unused"))),
    )
    const functions = Object.keys(client)
      .filter((key) => key !== "baseUrl")
      .toSorted()

    expect(functions).toEqual(entries.map(([name]) => name).toSorted())
  })
})

describe("every client function is called from the UI", () => {
  const code = sourceFiles(src)
    .map((file) => readFileSync(file, "utf8"))
    .join("\n")
  const called = (name: string) => new RegExp(`\\bapi\\.${name}\\(`).test(code)

  for (const [name, op] of entries)
    it(`${name} (${op}) is called`, () =>
      expect(called(name), `no call to api.${name}( under src/`).toBe(true))
})
