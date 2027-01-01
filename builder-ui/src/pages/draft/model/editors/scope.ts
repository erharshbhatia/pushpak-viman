/**
 * The data scope a node's panel offers: the fields an expression may read here
 * (`entities/flow/model/data-scope.ts`), in the catalog's words (`entities/flow/model/scope-words.ts`), each marked with
 * whether the conversation has saved it before this node (`entities/flow/model/slot-flow.ts`). Every picker in
 * a panel (conditions, splits, rules, values, inputs) reads it, so they agree on labels and on
 * what is on the path. A ready-made flow's outputs count on its outcome paths (`model/flow-facts`).
 */
import { useMemo } from "react"

import type { EditorCatalog } from "@/entities/flow"
import {
  dataScope,
  type ScopeEntry,
  wordScope,
  type ScopeVocabulary,
  slotFlowAt,
  vocabularyFrom,
} from "@/entities/flow"
import { useFlowFacts } from "@/pages/draft/model/flow-facts"

import { useEditorEnv } from "./env"

const vocabularies = new WeakMap<EditorCatalog, ScopeVocabulary>()

/** The catalog's words for fields and values (cached per catalog). */
export function scopeVocabulary(catalog: EditorCatalog): ScopeVocabulary {
  let found = vocabularies.get(catalog)

  if (!found) {
    const words = vocabularyFrom({
      tools: catalog.tools,
      types: catalog.types,
      eventSources: catalog.eventSources,
    })

    found = { types: catalog.types, valueLabels: words.valueLabels ?? new Map() }
    vocabularies.set(catalog, found)
  }

  return found
}

/** The worded scope at the edited node, with `locals` (the field's node-local names). */
export function useWordedScope(locals: readonly string[] = []): ScopeEntry[] {
  const env = useEditorEnv()
  const facts = useFlowFacts(env.spec, env.catalog.subgraphs)
  const key = locals.join(",")

  return useMemo(() => {
    const names = key ? key.split(",") : []

    return wordScope({
      scope: dataScope({ spec: env.spec, namedTypes: env.catalog.types, locals: names }),
      spec: env.spec,
      vocabulary: scopeVocabulary(env.catalog),
      flow: slotFlowAt({ spec: env.spec, nodeId: env.documentId ?? env.nodeId, facts }),
    })
  }, [env.spec, env.catalog, env.nodeId, env.documentId, facts, key])
}
