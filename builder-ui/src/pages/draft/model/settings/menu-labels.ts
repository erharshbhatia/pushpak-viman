/**
 * Moving older menu labels into the graph spec. An earlier build kept the label the author
 * typed in the draft's `layout`, under `menu_labels` (button id → label), because the spec had
 * no field for it; the engine never read it, so customers saw the workflow's name. The label now
 * lives in the spec (`intents[].menu_label`, by language), where the menu reads it.
 *
 * A draft saved by that build still has `layout.menu_labels`. When the draft is opened, each label
 * moves into the `en` label of the intent whose first menu button it names (a label already in
 * the spec wins), and `menu_labels` leaves the layout; the next save stores both. Pure.
 */

import { MENU_LABEL_LANGUAGE, menuButtonOf, menuLabelsOf } from "@/entities/flow"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The draft `layout` key that holds legacy menu labels (button id → label). */
export const LEGACY_MENU_LABELS_KEY = "menu_labels"

/** A draft's spec and layout, read or written together. */
export interface SpecAndLayout {
  spec: JsonObject
  layout: JsonObject | null
}

/** Button id → label from a layout's legacy `menu_labels` (blank labels dropped). */
export function legacyMenuLabels(layout: JsonObject | null): Record<string, string> {
  return Object.fromEntries(
    Object.entries(asObject(asObject(layout)[LEGACY_MENU_LABELS_KEY])).filter(
      (entry): entry is [string, string] => typeof entry[1] === "string" && entry[1].trim() !== "",
    ),
  )
}

interface MigrateMenuLabelsInput {
  spec: JsonObject
  layout: JsonObject | null
}

/**
 * The spec with every legacy layout label moved into its intent's `menu_label.en`, and the layout
 * without `menu_labels`. Returns the same objects when there is nothing to move.
 */
export function migrateMenuLabels({ spec, layout }: MigrateMenuLabelsInput): SpecAndLayout {
  if (layout === null || !(LEGACY_MENU_LABELS_KEY in layout)) return { spec, layout }

  const labels = legacyMenuLabels(layout)
  const { [LEGACY_MENU_LABELS_KEY]: _moved, ...rest } = layout
  const intents = Array.isArray(spec.intents) ? spec.intents : null

  if (intents === null) return { spec, layout: rest }

  const moved: JsonValue[] = []

  for (const raw of intents) {
    const intent = asObject(raw)
    const label = labels[menuButtonOf(intent)]
    const stored = menuLabelsOf(intent)

    if (label === undefined || (stored[MENU_LABEL_LANGUAGE] ?? "").trim() !== "") moved.push(raw)
    else moved.push({ ...intent, menu_label: { ...stored, [MENU_LABEL_LANGUAGE]: label } })
  }

  return { spec: { ...spec, intents: moved }, layout: rest }
}
