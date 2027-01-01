/**
 * A topic as the guide page draws it: each heading (level 2) with the fields (level 3) that
 * follow it, so the fields render as one list under their heading. Pure.
 */
import type { HelpEntry, HelpTopic } from "@/features/help"

export interface GuideSection {
  entry: HelpEntry
  fields: HelpEntry[]
}

/** The topic's headings, each with its fields; a field before any heading stands alone. */
export function sectionsOf(topic: HelpTopic): GuideSection[] {
  const sections: GuideSection[] = []

  for (const entry of topic.entries) {
    const last = sections.at(-1)

    if (entry.level === 3 && last) last.fields.push(entry)
    else sections.push({ entry, fields: [] })
  }

  return sections
}

/** The anchor of the heading that holds `anchor` (itself when it is a heading). */
export function headingOf(topic: HelpTopic, anchor: string): string | undefined {
  return sectionsOf(topic).find(
    (section) =>
      section.entry.anchor === anchor || section.fields.some((field) => field.anchor === anchor),
  )?.entry.anchor
}
