/**
 * A graph ref as the engine writes it (`id@3`, `id@draft:7`), read into a stored version or a
 * draft.
 */
import { defined } from "@/shared/lib/defined"

/** What a graph ref points at: a stored version, or a draft at a revision. */
export type GraphRefLink =
  | { kind: "version"; graphId: string; version: number }
  | { kind: "draft"; graphId: string; revision: number }

/** `id@3` or `id@draft:7`; anything else (the harness root, malformed) is null. */
export function parseTargetRef(ref: string | null | undefined): GraphRefLink | null {
  if (!ref) return null

  const draft = /^([a-z][a-z0-9_]*)@draft:(\d+)$/.exec(ref)

  if (draft)
    return { kind: "draft", graphId: defined(draft[1], "draft[1]"), revision: Number(draft[2]) }

  const version = /^([a-z][a-z0-9_]*)@([1-9]\d*)$/.exec(ref)

  if (version)
    return {
      kind: "version",
      graphId: defined(version[1], "version[1]"),
      version: Number(version[2]),
    }

  return null
}
