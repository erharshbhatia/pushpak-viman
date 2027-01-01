/**
 * What a card model needs besides the node, for the unit tests that read cards: the catalog's
 * forms, the story document and vocabulary, and every step's one name. These were the old
 * canvas's preparation helpers; the tests of `cardModel` and the story words keep them here.
 */
import type { CanvasNode } from "@/entities/flow/model/canvas-node"
import type { CardEnv } from "@/entities/flow/model/card-model"
import type { Forms } from "@/entities/flow/model/catalog"
import type { Stubs } from "@/entities/flow/model/declutter"
import type { HandleCatalog } from "@/entities/flow/model/handles"
import { canvasNodeNamesIn } from "@/entities/flow/model/node-names"
import {
  NO_VOCABULARY,
  storyDoc,
  type StoryDoc,
  type StoryVocabulary,
} from "@/entities/flow/model/story"
import type { JsonObject } from "@/shared/lib/json"

/** The parts of a card's environment that come from the document and the catalog. */
export interface CardContext {
  forms: Forms
  doc: StoryDoc
  vocabulary: StoryVocabulary
  /** Compact cards, all one size (the default), or the detailed story cards. */
  compact: boolean
}

/** The card context of a document. */
export function cardContext(
  spec: JsonObject,
  forms: Forms,
  vocabulary: StoryVocabulary = NO_VOCABULARY,
  compact = true,
): CardContext {
  return { forms, doc: storyDoc(spec, vocabulary), vocabulary, compact }
}

/** Every node's one name, by canvas id. */
export function cardNames(nodes: readonly CanvasNode[], context: CardContext): Map<string, string> {
  const named = canvasNodeNamesIn({
    nodes: nodes.map((n) => ({ id: n.id, type: n.data.type, properties: n.data.properties })),
    doc: context.doc,
    forms: context.forms,
    vocabulary: context.vocabulary,
  })

  return new Map(nodes.map((n) => [n.id, named.get(n.id) ?? "another step"]))
}

/** The whole card environment: the context, the handles, the hidden lines and the names. */
export function cardEnv(
  nodes: readonly CanvasNode[],
  stubs: Stubs,
  handles: HandleCatalog,
  context: CardContext,
): CardEnv {
  const names = cardNames(nodes, context)

  return { ...context, handles, stubs, nameOf: (id) => names.get(id) ?? "another step" }
}
