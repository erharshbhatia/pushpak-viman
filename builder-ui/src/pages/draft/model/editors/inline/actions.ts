/**
 * What inline create needs beyond a node's own config: a way to change the rest of
 * the working document (a new response, context slot or local type) without leaving the
 * canvas, and a way to add a node (the edge target picker's "+ new node here…"). The draft
 * editor's canvas tab provides them through the editor environment (`EditorEnv.inline`);
 * outside it (unit tests, read-only views) they are absent and inline create is not offered.
 */
import type { JsonObject } from "@/shared/lib/json"

import { useEditorEnv } from "../env"

/** A node inline create adds: its type, a free id, and the name the author typed. */
export interface InlineNode {
  type: string
  id: string
  title?: string
  /** Its settings (no `type`). */
  config?: JsonObject
}

/** What the canvas lets the step editor do to the document and its nodes. */
export interface InlineActions {
  /** Replace the working document's sections (not its nodes) with what `update` returns. */
  editSpec: (update: (spec: JsonObject) => JsonObject) => void
  /**
   * Add a node below the edited node, named `title` when the author typed a name, with `config`
   * as its settings when given ("End the conversation" makes a finished ending); resolves its canvas id.
   */
  createNode?: (node: InlineNode) => string | null
  /** Open a step in the panel and focus its first field (after "＋ new step here…"). */
  reveal?: (id: string) => void
  /**
   * Add a node of `type` in front of the edited node: every way into the edited node goes to
   * the new one, whose `next` leads on to it ("Add a lookup before it"); resolves the
   * new node's canvas id.
   */
  insertBefore?: (node: Omit<InlineNode, "config">) => string | null
}

/** The inline actions of the editor environment, or null where inline create is not offered. */
export function useInlineActions(): InlineActions | null {
  return useEditorEnv().inline ?? null
}
