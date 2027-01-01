/**
 * A reused flow opened in place: the stored version a SUBGRAPH step runs, laid out on its
 * own, to be drawn in a frame below the step that runs it. A view: nothing is edited or stored.
 */
import { useQuery } from "@tanstack/react-query"
import { useEffect, useState } from "react"

import { parseTargetRef } from "@/entities/flow"
import type { StoryVocabulary } from "@/entities/flow"
import { useApi } from "@/shared/api/builder/api-context"
import { versionQuery } from "@/shared/api/builder/queries"
import type { JsonObject } from "@/shared/lib/json"

import { arrange, type Arranged } from "../model/arrange"

/** A reused flow opened in place: its ref, its document, and its drawing. */
export interface InsideFlow {
  ref: string
  spec: JsonObject
  arranged: Arranged
}

/** A reused flow to draw in place, or why it cannot be drawn. */
export interface InsideState {
  flow: InsideFlow | null
  problem: string | null
}

/**
 * The flow `ref` names (`find_account@1`), laid out; `flow` is null while loading or not
 * stored.
 */
export function useInside(ref: string | null, vocabulary: StoryVocabulary): InsideState {
  const api = useApi()
  const link = parseTargetRef(ref)
  const stored = link?.kind === "version" ? link : null
  const version = useQuery({
    ...versionQuery({ api, graphId: stored?.graphId ?? "", version: stored?.version ?? 0 }),
    enabled: stored !== null,
    staleTime: Infinity,
  })
  const spec = version.data?.spec ?? null
  const [flow, setFlow] = useState<InsideFlow | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  useEffect(() => {
    if (!ref || !spec) return undefined

    let live = true

    // A small drawing: rows that stay close to the step it belongs to, and every exit drawn.
    void arrange({
      spec,
      vocabulary,
      options: {
        showAll: true,
        rows: "auto",
        canvas: { width: 1100, height: 620 },
      },
    }).then(
      (arranged) => {
        if (live) setFlow({ ref, spec, arranged })

        return undefined
      },
      (error: unknown) => {
        if (live) setFailed(String(error))
      },
    )

    return () => {
      live = false
    }
  }, [ref, spec, vocabulary])
  const problem =
    ref && !stored ? "This flow is not a stored version, so it has no page to draw." : failed

  return {
    flow: flow && flow.ref === ref ? flow : null,
    problem: version.isError ? "Could not read this flow." : problem,
  }
}
