/**
 * Everything one story card needs, from a canvas node and the edges leaving it: its
 * story (name, message, buttons, plain lines), its exits (worded, in business order, only those
 * that can happen, a loop or shared ending as "↺ back to <name>" / "→ <name>"), a guarded
 * BRANCH's condition rows, and the geometry the template draws and the layout reserves.
 * Pure. Made for the old canvas's node template and auto-layout; nothing imports it now.
 */

import type { JsonObject } from "@/shared/lib/json"

import type { NodeProperties } from "./canvas-node"
import type { Forms } from "./catalog"
import type { Stubs } from "./declutter"
import { nodeConfigOf } from "./document"
import { type HandleCatalog } from "./handles"
import { type StoryDoc, type StoryVocabulary } from "./story"

/** What a card needs besides its node: the catalog, the declutter stubs and the worded document. */
export interface CardEnv {
  handles: HandleCatalog
  stubs: Stubs
  forms: Forms
  doc: StoryDoc
  vocabulary: StoryVocabulary
  /** A node's name by canvas id (for "↺ back to <name>"). */
  nameOf: (nodeId: string) => string
  /** Compact cards, all one size (the canvas's default); detailed story cards when false. */
  compact?: boolean
}

/** The part of a canvas node a card reads. */
export interface CardNode {
  id: string
  type: string
  properties: NodeProperties
}

/** An edge leaving the node, as the card reads it. */
export interface CardEdge {
  id: string
  source: string
  target: string
  sourceHandle?: string | null | undefined
  data?: { edgeLabel?: string; form?: "single" | "list"; entry?: JsonObject } | undefined
}

/** The node's config as the document will store it (what the story reads). */
export function configOf(node: CardNode, forms: Forms): JsonObject {
  const { config } = nodeConfigOf(node.properties, forms[node.type] ?? [])

  // A name kept beside the form fields still names the card.
  if (typeof node.properties.title === "string" && config.title === undefined)
    config.title = node.properties.title

  return config
}
