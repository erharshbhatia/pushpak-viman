/**
 * Read and write one value inside a JSON document by path (`['calls', 'lookup', 'input']`),
 * immutably. Editors use these to change exactly one field of a node's config and leave every
 * other key (including ones no editor knows) as it was, so an edit never loses data.
 */
import type { JsonObject, JsonValue } from "@/shared/lib/json"

/** Keys and indexes from the root of a JSON document to one value. */
export type JsonPath = readonly (string | number)[]

/** The value at `path`, or undefined when the path does not exist. */
export function getAt(root: JsonValue | undefined, path: JsonPath): JsonValue | undefined {
  let current: JsonValue | undefined = root

  for (const part of path) {
    if (current === null || current === undefined || typeof current !== "object") return undefined

    if (Array.isArray(current)) {
      if (typeof part !== "number") return undefined

      current = current[part]
    } else {
      if (typeof part !== "string") return undefined

      current = current[part]
    }
  }

  return current
}

interface SetAtInput {
  root: JsonObject
  path: JsonPath
  value: JsonValue | undefined
}

/**
 * `root` with the value at `path` replaced; `undefined` removes the key (or array item).
 * Missing parents are created as objects (or arrays for numeric parts).
 */
export function setAt({ root, path, value }: SetAtInput): JsonObject {
  const [head, ...rest] = path

  // An object has no indexes: a numeric first part addresses nothing (`getAt` reads undefined).
  if (typeof head !== "string") return root

  return setKey({ node: root, key: head, rest, value })
}

interface SetInInput {
  node: JsonValue | undefined
  head: string | number
  rest: JsonPath
  value: JsonValue | undefined
}

/** `node` with the value at `[head, ...rest]` replaced (see `setAt`). */
function setIn({ node, head, rest, value }: SetInInput): JsonValue {
  return typeof head === "number"
    ? setIndex({ node, index: head, rest, value })
    : setKey({ node, key: head, rest, value })
}

interface SetIndexInput {
  node: JsonValue | undefined
  index: number
  rest: JsonPath
  value: JsonValue | undefined
}

function setIndex({ node, index, rest, value }: SetIndexInput): JsonValue[] {
  const list = Array.isArray(node) ? [...node] : []
  const [next, ...after] = rest

  if (next !== undefined) list[index] = setIn({ node: list[index], head: next, rest: after, value })
  else if (value === undefined) list.splice(index, 1)
  else list[index] = value

  return list
}

interface SetKeyInput {
  node: JsonValue | undefined
  key: string
  rest: JsonPath
  value: JsonValue | undefined
}

function setKey({ node, key, rest, value }: SetKeyInput): JsonObject {
  const object: JsonObject =
    node !== null && typeof node === "object" && !Array.isArray(node) ? { ...node } : {}
  const [next, ...after] = rest

  if (next !== undefined) object[key] = setIn({ node: object[key], head: next, rest: after, value })
  else if (value === undefined) delete object[key]
  else object[key] = value

  return object
}

interface RenameKeyInput {
  root: JsonObject
  path: JsonPath
  from: string
  to: string
}

/** Rename a key of the object at `path`, keeping key order (map editors). */
export function renameKey({ root, path, from, to }: RenameKeyInput): JsonObject {
  const target = getAt(root, path)

  if (target === null || typeof target !== "object" || Array.isArray(target) || from === to)
    return root

  const renamed: JsonObject = {}

  for (const [key, value] of Object.entries(target)) renamed[key === from ? to : key] = value

  return setAt({ root, path, value: renamed })
}

/** `nodes.<id>.edges.next[0].when` style text for a path inside node `nodeId`. */
export function yamlPathOf(nodeId: string, path: JsonPath): string {
  let text = `nodes.${nodeId}`

  for (const part of path) text += typeof part === "number" ? `[${part}]` : `.${part}`

  return text
}
