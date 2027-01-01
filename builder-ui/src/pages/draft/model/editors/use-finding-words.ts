/**
 * The finding words for a spec (`finding-words.ts`), with the catalog's tool titles once they
 * have loaded and each node type's panel field labels from the editor registry
 * (`ui/editors/registry.ts`, passed in as `fieldsOf`).
 */
import { useMemo } from "react"

import { useEditorCatalog } from "@/entities/flow"
import type { FindingWords } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import { findingWordsFor, type FieldsOf } from "./finding-words"

/** The finding words for a document, kept while the document, catalog and fields stay. */
export function useFindingWords(spec: JsonObject, fieldsOf: FieldsOf): FindingWords {
  const catalog = useEditorCatalog()
  const tools = catalog.status === "ready" ? catalog.catalog.tools : null

  return useMemo(
    () => findingWordsFor({ spec, tools: tools ?? [], fieldsOf }),
    [spec, tools, fieldsOf],
  )
}
