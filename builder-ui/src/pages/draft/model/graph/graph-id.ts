/** A graph id (graph-format §2.1): lowercase letters, digits and `_`, starting with a letter. */
const GRAPH_ID = /^[a-z][a-z0-9_]*$/

export function isGraphId(value: string): boolean {
  return GRAPH_ID.test(value)
}
