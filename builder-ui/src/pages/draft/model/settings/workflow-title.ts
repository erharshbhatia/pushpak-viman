/** Renaming the workflow from Settings → About. Pure. */
import { nameOf, renameIntent, withKey, specHeader } from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

/**
 * The workflow renamed to `title`; a way to start still named after the old name follows it,
 * so "What the customer wants" never keeps a stale name.
 */
export function withTitle(spec: JsonObject, title: string): JsonObject {
  const header = specHeader(spec)
  const old = header.title?.trim() ?? ""
  let next = withKey({ document: spec, key: "graph", value: { ...header.stored, title } })
  const intents = Array.isArray(spec.intents) ? spec.intents : []

  intents.forEach((raw, index) => {
    if (old !== "" && nameOf(asObject(raw)).trim() === old) {
      next = withKey({
        document: next,
        key: "intents",
        value: renameIntent({
          intents: Array.isArray(next.intents) ? next.intents : [],
          index,
          name: title,
        }),
      })
    }
  })

  return next
}
