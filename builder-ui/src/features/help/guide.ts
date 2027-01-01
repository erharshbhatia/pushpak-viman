/**
 * The guide's topics, their search text and the renderer. Import it only from lazily loaded
 * code (the guide page; the drawer's panel reads the same files from inside the slice): it
 * carries every topic's text.
 */
export { childrenOf, findTopic, HELP_TOPICS, resolveRef, topicsByGroup } from "./model/content"
export type { Resolved } from "./model/content"
export { blockTexts, linksOf, parseInline, plain } from "./lib/text"
export { EntryBody, FieldRequirement, HelpNav, RichText } from "./ui/render"
