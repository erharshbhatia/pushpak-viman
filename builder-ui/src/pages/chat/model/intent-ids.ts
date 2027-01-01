/** The intent ids a root graph declares, for a test chat's start choices. */
import { asObject, type JsonObject } from "@/shared/lib/json"

/** The intent ids a root graph declares (the `start` choices). */
export function intentIds(spec: JsonObject): string[] {
  const raw = spec.intents

  if (!Array.isArray(raw)) return []

  return raw.flatMap((intent) => {
    const id = asObject(intent).id

    return typeof id === "string" ? [id] : []
  })
}
