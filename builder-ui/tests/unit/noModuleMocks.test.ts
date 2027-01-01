/**
 * No unit test mocks a module. Tests pass their dependencies in through a real seam (a prop, a
 * provider, a fetch function), so a moved or renamed module fails to import instead of being
 * swapped out silently through a stale path.
 */
import { readdirSync, readFileSync, statSync } from "node:fs"
import { join } from "node:path"
import { fileURLToPath } from "node:url"

import { describe, expect, it } from "vitest"

const unitDir = fileURLToPath(new URL(".", import.meta.url))
// A module mock call in any form: string path, `import("…")` path, typed, or the doMock variant.
const MODULE_MOCK = /\bvi\s*\.\s*(?:mock|doMock)\s*[(<]/

/** The TypeScript files under tests/unit, as paths, this one included. */
function testFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)

    if (statSync(path).isDirectory()) return testFiles(path)

    return /\.tsx?$/.test(name) ? [path] : []
  })
}

/** A call on `vi`, built here so this file's own text holds no mock call for the scan to find. */
function viCall(method: string, args: string): string {
  return `vi.${method}(${args})`
}

describe("module mocking", () => {
  it("is checked across every test file under tests/unit", () => {
    const files = testFiles(unitDir)

    expect(files.length).toBeGreaterThan(100)
    expect(files).toContain(fileURLToPath(import.meta.url))
    expect(files).toContain(join(unitDir, "support", "render.tsx"))
  })

  it("is found in the string, import and doMock forms", () => {
    expect(MODULE_MOCK.test(viCall("mock", `"@/shared/api"`))).toBe(true)
    expect(MODULE_MOCK.test(viCall("mock", `import("@/shared/api")`))).toBe(true)
    expect(MODULE_MOCK.test(viCall("doMock", `"./support/render", () => ({})`))).toBe(true)
    expect(MODULE_MOCK.test(viCall("fn", ""))).toBe(false)
  })

  it("is used by no test file under tests/unit", () => {
    const mocking = testFiles(unitDir).filter((file) =>
      MODULE_MOCK.test(readFileSync(file, "utf8")),
    )

    expect(mocking.map((file) => file.slice(unitDir.length))).toEqual([])
  })
})
