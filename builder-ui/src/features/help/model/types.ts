/**
 * Typed contracts of the in-app help: a guide is a list of topics, a topic a list
 * of entries, an entry a list of blocks. Content is data, not markup, so search reads the same
 * text the page shows and unit tests can check it without React. Inline text may hold
 * `code` spans and links written `[label](topic#anchor)`. Pure: no React.
 */

/** Where a topic sits in the table of contents, in this order. */
export const TOPIC_GROUPS = [
  "Start here",
  "Settings",
  "Cards",
  "Try, test and go live",
  "Reference",
  "For developers",
] as const
export type TopicGroup = (typeof TOPIC_GROUPS)[number]

/** A help location: a topic page and, optionally, one entry on it. */
export interface HelpRef {
  topic: string
  anchor?: string
}

/** A common mistake and the validation code that reports it (if one does). */
export interface Mistake {
  code?: string
  text: string
}

/** Catalog data a block renders live from the builder API, so it stays true to the engine. */
export type LiveSource =
  | { what: "nodeTypes" }
  | { what: "nodeEdges"; type: string }
  | { what: "unlistedNodeFields"; type: string }
  | { what: "functions" }
  | { what: "filters" }

/** Schema metadata (required, options, default, engine description) shown next to a field. */
export type SchemaField =
  | { scope: "node"; type: string; path: readonly string[] }
  | { scope: "section"; def: string; field: string }

/** One block of an entry's content. */
export type Block =
  | { kind: "p"; text: string }
  | { kind: "list"; items: readonly string[] }
  | { kind: "ordered"; items: readonly string[] }
  | { kind: "table"; head: readonly string[]; rows: readonly (readonly string[])[] }
  /** Illustrative code with no tenant words in it. */
  | { kind: "code"; text: string }
  /**
   * An excerpt of a stored graph (tests/fixtures/graphs): `yaml` is a subset of the value at
   * `path` in `graph`'s spec (a unit test checks it), shown marked as an example.
   */
  | { kind: "example"; graph: string; path: readonly string[]; yaml: string; note?: string }
  | { kind: "mistakes"; items: readonly Mistake[] }
  | { kind: "note"; text: string }
  | { kind: "live"; source: LiveSource }

/** One entry of a topic: a heading (level 2) or a field under it (level 3). */
export interface HelpEntry {
  /** Unique within its topic; the `#anchor` of deep links. */
  anchor: string
  title: string
  /** 2: a heading of the topic; 3: a field or item under the heading before it. */
  level: 2 | 3
  blocks: readonly Block[]
  /** Extra words search should match (synonyms, codes). */
  keywords?: readonly string[]
  schema?: SchemaField
}

/** One page of the guide. */
export interface HelpTopic {
  /** The `/help/<id>` path segment. */
  id: string
  group: TopicGroup
  title: string
  summary: string
  entries: readonly HelpEntry[]
}

/** A paragraph block. */
export function p(text: string): Block {
  return { kind: "p", text }
}

/** A bullet list block. */
export function list(...items: string[]): Block {
  return { kind: "list", items }
}

/** A numbered list block. */
export function ordered(...items: string[]): Block {
  return { kind: "ordered", items }
}

/** A highlighted note block. */
export function note(text: string): Block {
  return { kind: "note", text }
}

export function code(text: string): Block {
  return { kind: "code", text }
}

/** A table block: a header row and body rows. */
export function table(head: string[], rows: string[][]): Block {
  return { kind: "table", head, rows }
}

export function mistakes(...items: Mistake[]): Block {
  return { kind: "mistakes", items }
}

interface ExampleInput {
  graph: string
  path: string[]
  yaml: string
  caption?: string
}

/** An excerpt of a stored graph at `path`, with an optional caption. */
export function example({ graph, path, yaml, caption }: ExampleInput): Block {
  return caption === undefined
    ? { kind: "example", graph, path, yaml }
    : { kind: "example", graph, path, yaml, note: caption }
}

interface EntryInput {
  anchor: string
  title: string
  blocks: Block[]
  extra?: Partial<HelpEntry>
}

/** A level-2 entry: a heading of the topic. */
export function entry({ anchor, title, blocks, extra = {} }: EntryInput): HelpEntry {
  return { anchor, title, level: 2, blocks, ...extra }
}

interface FieldInput {
  anchor: string
  title: string
  blocks: Block[]
  extra?: Partial<HelpEntry>
}

/** A level-3 entry: a field or item under the heading before it. */
export function field({ anchor, title, blocks, extra = {} }: FieldInput): HelpEntry {
  return { anchor, title, level: 3, blocks, ...extra }
}
