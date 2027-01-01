/**
 * A node's name as the author typed it. The name lives in the node spec, as
 * `spec.nodes[<id>].title`: every save writes it there (`document.ts`, `flow-edits.ts`).
 * Drafts saved before the spec had a `title` kept it in the layout metadata instead
 * (`layout.nodes[<id>].title`), so `titleOf` still falls back to that when the spec has none.
 *
 * This module is the one seam: every read of a name from a spec goes through `titleOf`, and the
 * canvas carries the name under `TITLE_PROPERTY` between load and save. Pure.
 */
import { asObject, type JsonObject } from "@/shared/lib/json"

import { specNode } from "./spec"

/** The canvas node property that carries the name between load and save. */
export const TITLE_PROPERTY = "title"

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value.trim() : null
}

interface TitleOfInput {
  spec: JsonObject
  layout: JsonObject | null
  id: string
}

/** The author's name for node `id`: the spec's `title` first, then the layout's (older drafts). */
export function titleOf({ spec, layout, id }: TitleOfInput): string | null {
  const fromSpec = text(specNode(spec, id)?.title)

  if (fromSpec) return fromSpec

  return layout ? text(asObject(asObject(layout.nodes)[id]).title) : null
}

interface DisplayNameOfInput {
  spec: JsonObject
  layout: JsonObject | null
  id: string
}

/** What a node is called on screen: its name, else its id. */
export function displayNameOf({ spec, layout, id }: DisplayNameOfInput): string {
  return titleOf({ spec, layout, id }) ?? id
}
