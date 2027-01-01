/** Where a ref field's choices live in the document: responses, prompts or policies. */

import type { documentRefs } from "@/entities/flow"

import type { RefSource } from "../types"

/** The document section each ref source picks from. */
export const REF_SECTION = {
  response: "responses",
  prompt: "prompts",
  policy: "policies",
} as const satisfies Record<RefSource, string>

/** The ids a ref field of `source` can pick, from the document's refs. */
export function refOptions(source: RefSource, refs: ReturnType<typeof documentRefs>): string[] {
  return refs[REF_SECTION[source]]
}
