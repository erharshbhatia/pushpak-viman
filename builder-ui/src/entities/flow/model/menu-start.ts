/**
 * The menu code a test chat starts a workflow with. A preview starts a workflow that is on the
 * menu by sending the menu's own choice, `re1c:intent:<INTENT>` (no model call), so the chat
 * and a test saved from it show that code as what the customer "said". Authors read it in
 * words: "Starts ‘Restart my instance’ from the menu". The code itself stays in a saved test, so the
 * test keeps starting the same way. Pure.
 */

import { asObject, type JsonObject } from "@/shared/lib/json"

import { humanize } from "./names"

const MENU_START = /^re1c:intent:([A-Za-z0-9_.-]+)$/

/** The intent a menu start names, or null for anything a customer typed. */
export function menuIntent(text: string | null | undefined): string | null {
  return MENU_START.exec((text ?? "").trim())?.[1] ?? null
}

/** How the menu shows an intent: its `menu_label` (English first), else the intent in words. */
export function menuLabel(intent: string, spec?: JsonObject | null): string {
  const intents = Array.isArray(spec?.intents) ? spec.intents : []
  const found = intents.find((i) => asObject(i).id === intent)
  const labels = asObject(asObject(found).menu_label)
  const label = [labels.en, ...Object.values(labels)].find((l) => typeof l === "string" && l.trim())

  return typeof label === "string" ? label.trim() : humanize(intent)
}

/** `Starts ‘Restart my instance’ from the menu`, or null when `text` is not a menu start. */
export function menuStartWords(
  text: string | null | undefined,
  spec?: JsonObject | null,
): string | null {
  const intent = menuIntent(text)

  return intent ? `Starts ‘${menuLabel(intent, spec)}’ from the menu` : null
}
