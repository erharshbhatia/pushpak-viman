/**
 * Help: the guide's links and types, and the "?" with the drawer it opens over the page. Cheap
 * to import anywhere. The topics themselves and the renderer are in `@/features/help/guide`,
 * which only lazily loaded code imports, so the first page never carries the guide's text.
 */
export {
  COMMON_NODE_KEYS,
  edgeAnchor,
  helpHref,
  helpRef,
  nodeTopic,
  sectionTopic,
  TOPICS,
} from "./lib/refs"
export type {
  Block,
  HelpEntry,
  HelpRef,
  HelpTopic,
  LiveSource,
  Mistake,
  SchemaField,
  TopicGroup,
} from "./model/types"
/** The "?" next to a field or panel, and the drawer it opens over the page. */
export { HelpDrawerProvider } from "./ui/HelpDrawer"
export { HelpLink, useHelpDrawer } from "./ui/HelpLink"
