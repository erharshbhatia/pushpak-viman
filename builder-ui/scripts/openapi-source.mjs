// Where the API type generators (gen-api.mjs, gen-chat-api.mjs) read engine-api's OpenAPI document:
// a saved file when OPENAPI_FILE names one, else a running engine-api (ENGINE_API).
import { readFile } from "node:fs/promises"

const REF = "#/components/schemas/"
const DEFAULT_API = "http://127.0.0.1:8080"

/** The document's paths under `prefix`, with only the component schemas they reference. */
export async function openapiUnder(prefix) {
  const { document, source } = await load()
  const paths = Object.fromEntries(
    Object.entries(document.paths ?? {}).filter(([path]) => path.startsWith(prefix)),
  )

  if (Object.keys(paths).length === 0) throw new Error(`${source} serves no ${prefix} paths`)

  const components = reachable(document.components ?? {}, paths)

  return { document: { ...document, paths, components }, count: Object.keys(paths).length }
}

async function load() {
  const file = process.env.OPENAPI_FILE

  if (file) return { document: JSON.parse(await readFile(file, "utf8")), source: file }

  const base = (process.env.ENGINE_API ?? process.env.VITE_ENGINE_API ?? DEFAULT_API).replace(
    /\/$/,
    "",
  )
  const response = await fetch(`${base}/openapi.json`, { signal: AbortSignal.timeout(15000) })

  if (!response.ok) throw new Error(`GET ${base}/openapi.json: HTTP ${response.status}`)

  return { document: await response.json(), source: base }
}

/** Only the component schemas `roots` references, directly or through other schemas. */
function reachable(components, roots) {
  const schemas = components.schemas ?? {}
  const keep = new Set()
  const visit = (value) => {
    if (Array.isArray(value)) return value.forEach(visit)

    if (value === null || typeof value !== "object") return

    for (const [key, child] of Object.entries(value)) {
      if (key !== "$ref" || typeof child !== "string" || !child.startsWith(REF)) {
        visit(child)
        continue
      }

      const name = child.slice(REF.length)

      if (keep.has(name)) continue

      keep.add(name)
      visit(schemas[name])
    }
  }

  visit(roots)

  return {
    ...components,
    schemas: Object.fromEntries(Object.entries(schemas).filter(([name]) => keep.has(name))),
  }
}
