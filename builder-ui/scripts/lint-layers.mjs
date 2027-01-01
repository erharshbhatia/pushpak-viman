// Checks the Feature-Sliced Design import rule on the layers in CHECKED: a file
// may import only from layers below its own (app → pages → widgets → features → entities →
// shared) or from its own slice; app and shared have no slices, so their segments import each
// other freely.
// A slice in a PUBLIC layer is reached from outside only through its public API: its
// `index.ts` (`@/features/help`), or a second entry point listed in ENTRY_POINTS.
// Inside a layer, segments keep their direction too: a `model/` file never imports a `ui/` one
// (its own slice's, another's, or `@/shared/ui`); the ui draws what the model holds.
//
//   npm run lint:layers
import { readdirSync, readFileSync, statSync } from "node:fs"
import { dirname, join, relative, resolve } from "node:path"
import { fileURLToPath } from "node:url"

const root = fileURLToPath(new URL("..", import.meta.url))
const src = join(root, "src")

const LAYERS = ["shared", "entities", "features", "widgets", "pages", "app"]
/** The layers, or single slices of a layer, whose imports are checked. */
const CHECKED = new Set(["shared", "entities", "features", "pages"])
/** The sliced layers whose slices expose a public API. */
const PUBLIC = new Set(["entities", "features", "pages"])
/**
 * Second entry points beside a slice's `index.ts`, each kept apart so a lazy chunk stays out of
 * the first load: the guide's text (`features/help/guide.ts`) and the draft editor's lazy tabs
 * (`pages/draft/tabs.ts`). Nothing else in a slice may be imported from outside it.
 */
const ENTRY_POINTS = new Set(["features/help/guide", "pages/draft/tabs"])

const SPECIFIER =
  /(?:\bfrom\s*|\bimport\s*\(\s*|^\s*import\s+|\bexport\s+\*\s+from\s*)(["'])([^"'\n]+)\1/gm

function* sourceFiles(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)

    if (statSync(path).isDirectory()) yield* sourceFiles(path)
    else if (/\.(ts|tsx)$/.test(name) && !name.endsWith(".d.ts")) yield path
  }
}

/** The top folder under src a path sits in (a layer). */
function topOf(path) {
  return relative(src, path).split("/")[0]
}

/** The slice a path in a sliced layer sits in (`pages/draft`), or the layer itself. */
function sliceOf(path) {
  const [layer, slice] = relative(src, path).split("/")

  return layer === "shared" || layer === "app" ? layer : `${layer}/${slice}`
}

/** The file a specifier names, as a path under src, or null for a package. */
function targetOf(specifier, file) {
  if (specifier.startsWith("@/")) return join(src, specifier.slice(2))

  if (specifier.startsWith(".")) return resolve(dirname(file), specifier)

  return null
}

/** The segment a path under src sits in (`model`, `ui`, …): the folder below its slice. */
function segmentOf(path) {
  const parts = relative(src, path).split("/")

  return parts[0] === "shared" || parts[0] === "app" ? parts[1] : parts[2]
}

const problems = []

/** The slice whose public API a target inside another slice of a PUBLIC layer skips, or null. */
function deepImport(target, file) {
  const [layer, slice, ...rest] = relative(src, target).split("/")
  const entry = `${layer}/${slice}/${rest.join("/")}`.replace(/\.tsx?$/, "")

  return PUBLIC.has(layer) &&
    rest.length > 0 &&
    !ENTRY_POINTS.has(entry) &&
    sliceOf(target) !== sliceOf(file)
    ? `${layer}/${slice}`
    : null
}

for (const file of sourceFiles(src)) {
  const layer = topOf(file)
  const checked = CHECKED.has(layer) || CHECKED.has(sliceOf(file))
  const rank = LAYERS.indexOf(layer)

  for (const [, , specifier] of readFileSync(file, "utf8").matchAll(SPECIFIER)) {
    const target = targetOf(specifier, file)

    if (target === null) continue

    if (segmentOf(file) === "model" && segmentOf(target) === "ui")
      problems.push(`${relative(root, file)}: imports "${specifier}" (model → ui)`)

    const slice = deepImport(target, file)

    if (slice !== null)
      problems.push(`${relative(root, file)}: imports "${specifier}" past ${slice}'s public API`)

    if (!checked) continue

    const to = topOf(target)
    const below = LAYERS.includes(to) && LAYERS.indexOf(to) < rank

    if (below || sliceOf(target) === sliceOf(file)) continue

    problems.push(`${relative(root, file)}: imports "${specifier}" (${layer} → ${to})`)
  }
}

if (problems.length > 0) {
  console.error(
    `${problems.length} imports break the layer or segment rule:\n  ${problems.join("\n  ")}`,
  )
  process.exit(1)
}

console.log(`layers clean: ${[...CHECKED].join(", ")}; no model → ui imports`)
