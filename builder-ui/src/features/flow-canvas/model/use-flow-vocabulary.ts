/**
 * The catalog words the flow canvas names steps with (tools, types, reusable parts, event
 * sources), read once through the app's API client (`useEditorCatalog`, GET only). `null` while
 * the catalog loads, so the canvas lays out once with the real names instead of twice.
 */
import { useMemo } from "react"

import { useEditorCatalog, vocabularyFrom } from "@/entities/flow"
import type { StoryVocabulary } from "@/entities/flow"

/** The canvas's catalog words: loading, failed, or ready. */
export type FlowVocabularyState =
  | { status: "pending" }
  | { status: "error"; error: unknown }
  | { status: "ready"; vocabulary: StoryVocabulary }

/** The catalog words the canvas names steps with, read once; pending while the catalog loads. */
export function useFlowVocabulary(): FlowVocabularyState {
  const editor = useEditorCatalog()
  const ready = editor.status === "ready" ? editor.catalog : null
  const vocabulary = useMemo(
    () =>
      ready
        ? vocabularyFrom({
            tools: ready.tools,
            types: ready.types,
            subgraphs: ready.subgraphs,
            eventSources: ready.eventSources,
          })
        : null,
    [ready],
  )

  if (editor.status === "error") return { status: "error", error: editor.error }

  return vocabulary ? { status: "ready", vocabulary } : { status: "pending" }
}
