/**
 * Start a new workflow: blank from one named step, from a graph template, or as a copy of an
 * existing workflow. The new-workflow page and the detail page's "Duplicate" use it.
 */
export { isActionPlaceholderNote, TEMPLATES } from "./config/templates"
export { phrasesFrom, startFromNode, type NewGraphStart } from "./model/new-graph"
export { useStartFrom, type StartSource } from "./model/start-from"
