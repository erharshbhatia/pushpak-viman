/**
 * The catalog's words for naming nodes outside the canvas: the panel, the draft pages,
 * Settings and the test chat name a node exactly as its card does
 * (`entities/flow/model/node-names.ts`), with the tool, ready-made flow and event-source titles
 * from the editor catalog (cached for the session). While the catalog loads, names fall back to
 * plain words.
 */
import { useMemo } from "react"

import { useEditorCatalog } from "@/entities/flow/api/editor-catalog"
import { specNodeNames } from "@/entities/flow/model/node-names"
import { NO_VOCABULARY, type StoryVocabulary } from "@/entities/flow/model/story"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import type { JsonObject } from "@/shared/lib/json"

/** The catalog's naming words for nodes; plain words while the catalog loads. */
export function useNodeVocabulary(): StoryVocabulary {
  const editor = useEditorCatalog()
  const ready = editor.status === "ready" ? editor.catalog : null

  return useMemo(
    () =>
      ready
        ? vocabularyFrom({
            tools: ready.tools,
            types: ready.types,
            subgraphs: ready.subgraphs,
            eventSources: ready.eventSources,
          })
        : NO_VOCABULARY,
    [ready],
  )
}

/** Node id → name for `spec` (empty while there is no document). */
export function useSpecNodeNames(spec: JsonObject | null | undefined): ReadonlyMap<string, string> {
  const vocabulary = useNodeVocabulary()

  return useMemo(
    () => (spec ? specNodeNames(spec, vocabulary) : new Map<string, string>()),
    [spec, vocabulary],
  )
}
