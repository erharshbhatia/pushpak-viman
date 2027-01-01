/**
 * Draws help content: inline text, blocks, one entry, and the live blocks that read the
 * builder API's catalog (node types and their edge labels, unlisted fields, CEL functions,
 * template filters) and the schema metadata of a field. Shared by the guide page and the
 * help drawer; `HelpNav` decides what a link inside the text does (navigate, or open in the
 * drawer).
 */
import { CaretRightIcon } from "@phosphor-icons/react"
import { createContext, useContext, type ReactNode } from "react"
import { Link } from "react-router-dom"

import {
  useEditorCatalog,
  useFilters,
  useGraphSchema,
  NODE_TYPES,
  type NodeTypeName,
} from "@/entities/flow"
import type { FieldInfo } from "@/entities/flow"
import { cn } from "@/shared/lib/cn"
import { isOneOf, lookup } from "@/shared/lib/guards"
import { unreachable } from "@/shared/lib/unreachable"
import { Badge } from "@/shared/ui/badge"

import { COMMON_NODE_KEYS, helpHref, helpRef, nodeTopic } from "../lib/refs"
import { nodeFieldMeta, sectionFieldMeta } from "../lib/schema-meta"
import { blockTexts, parseInline, plain, textKeys } from "../lib/text"
import { resolveRef } from "../model/content"
import { FILTER_HELP, FUNCTION_HELP } from "../model/content/expressions"
import { NODE_HELP } from "../model/content/nodes"
import type { Block, HelpEntry, HelpRef, LiveSource, SchemaField } from "../model/types"

/** What a link inside help text does: by default, navigate to the guide page. */
export const HelpNav = createContext<((ref: HelpRef) => void) | null>(null)

const LINK = "font-medium text-primary underline-offset-2 hover:underline"
const CODE = "rounded-xs bg-subtle px-1 py-px font-mono text-[0.92em] text-text"
const BODY = "text-base leading-[22px] text-gray-700"
const MUTED = "text-sm leading-sm text-text-tertiary"

function HelpTextLink({ to, children }: { to: HelpRef; children: ReactNode }) {
  const open = useContext(HelpNav)

  if (open)
    return (
      <a
        href={helpHref(to)}
        className={LINK}
        onClick={(e) => {
          e.preventDefault()
          open(to)
        }}
      >
        {children}
      </a>
    )

  return (
    <Link to={helpHref(to)} className={LINK}>
      {children}
    </Link>
  )
}

/** Inline help text: `code`, **bold** and links to other entries. */
export function RichText({ text }: { text: string }) {
  return (
    <>
      {parseInline(text).map((s) => {
        switch (s.kind) {
          case "text":
            return <span key={s.at}>{s.text}</span>
          case "code":
            return (
              <code key={s.at} className={CODE}>
                {s.text}
              </code>
            )
          case "bold":
            return (
              <strong key={s.at} className="font-semibold text-text">
                {s.text}
              </strong>
            )
          case "link":
            return (
              <HelpTextLink key={s.at} to={s.ref}>
                {s.text}
              </HelpTextLink>
            )
          default:
            return unreachable(s)
        }
      })}
    </>
  )
}

/** One block of an entry: a paragraph, list, table, code, example, mistakes or live data. */
export function BlockView({ block }: { block: Block }) {
  switch (block.kind) {
    case "p":
      return (
        <p className={BODY}>
          <RichText text={block.text} />
        </p>
      )
    case "note":
      return (
        <p className="rounded-md border border-primary-border bg-blue-25 px-3.5 py-2.5 text-sm leading-sm text-gray-700">
          <RichText text={block.text} />
        </p>
      )
    case "list":
      return (
        <ul className={cn(BODY, "flex list-disc flex-col gap-1.5 pl-5 marker:text-gray-400")}>
          {textKeys(block.items, (item) => item).map(([key, item]) => (
            <li key={key}>
              <RichText text={item} />
            </li>
          ))}
        </ul>
      )
    case "ordered":
      return (
        <ol className={cn(BODY, "flex list-decimal flex-col gap-1.5 pl-5 marker:text-gray-500")}>
          {textKeys(block.items, (item) => item).map(([key, item]) => (
            <li key={key}>
              <RichText text={item} />
            </li>
          ))}
        </ol>
      )
    case "table":
      return (
        <HelpTable head={block.head}>
          {textKeys(block.rows, (row) => row.join("|")).map(([key, row]) => (
            <tr key={key}>
              {textKeys(row, (cell) => cell).map(([cellKey, cell]) => (
                <HelpCell key={cellKey}>
                  <RichText text={cell} />
                </HelpCell>
              ))}
            </tr>
          ))}
        </HelpTable>
      )
    case "code":
      return <Code>{block.text}</Code>
    case "example":
      return (
        <figure className="flex flex-col gap-1.5" data-testid="help-example">
          <figcaption className={MUTED}>
            Example from a stored graph: <code className={CODE}>{block.graph}</code>
            {block.path.length > 0 ? (
              <>
                {" "}
                at <code className={CODE}>{block.path.join(".")}</code>
              </>
            ) : null}
            {block.note ? <span> ({block.note})</span> : null}
          </figcaption>
          <Code>{block.yaml}</Code>
        </figure>
      )
    case "mistakes":
      return (
        <ul className="flex flex-col gap-2">
          {textKeys(block.items, (m) => `${m.code ?? ""} ${m.text}`).map(([key, m]) => (
            <li key={key} className={cn(BODY, "flex items-baseline gap-2.5")}>
              {m.code ? (
                <HelpTextLink to={helpRef.code(m.code)}>
                  <span className="inline-flex rounded-xs border border-warning-border bg-warning-bg px-1.5 font-mono text-xs leading-[18px] text-warning-text">
                    {m.code}
                  </span>
                </HelpTextLink>
              ) : null}
              <span>
                <RichText text={m.text} />
              </span>
            </li>
          ))}
        </ul>
      )
    case "live":
      return <LiveBlock source={block.source} />
    default:
      return unreachable(block)
  }
}

/** A stable key for a block: its text, or for a live block what it reads. */
function blockKey(block: Block): string {
  if (block.kind === "live") return `live:${JSON.stringify(block.source)}`

  return `${block.kind}:${blockTexts(block).join("|")}`
}

/** An entry's blocks, then its field's technical details when it has a schema. */
export function EntryBody({ entry }: { entry: HelpEntry }) {
  return (
    <>
      {textKeys(entry.blocks, blockKey).map(([key, block]) => (
        <BlockView key={key} block={block} />
      ))}
      {entry.schema ? <SchemaMeta field={entry.schema} /> : null}
    </>
  )
}

function Code({ children }: { children: string }) {
  return (
    <pre className="overflow-x-auto rounded-md border border-border bg-gray-25 px-4 py-3 font-mono text-[12.5px] leading-[20px] text-text">
      {children}
    </pre>
  )
}

function HelpTable({
  head,
  children,
  testId,
}: {
  head: readonly string[]
  children: ReactNode
  testId?: string
}) {
  return (
    <div className="overflow-x-auto rounded-md border border-border bg-surface">
      <table className="w-full border-collapse text-left" data-testid={testId}>
        <thead>
          <tr className="border-b border-border bg-gray-25">
            {textKeys(head, (h) => h).map(([key, h]) => (
              <th
                key={key}
                scope="col"
                className="px-4 py-2 text-xs leading-xs font-medium text-text-tertiary"
              >
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="[&>tr:not(:last-child)]:border-b [&>tr:not(:last-child)]:border-border">
          {children}
        </tbody>
      </table>
    </div>
  )
}

function HelpCell({ children, colSpan }: { children: ReactNode; colSpan?: number }) {
  return (
    <td
      colSpan={colSpan}
      className="px-4 py-2.5 align-top text-sm leading-[20px] text-gray-700 first:whitespace-nowrap"
    >
      {children}
    </td>
  )
}

/** The engine's schema details for a field, or null while they load or when it has none. */
function useFieldMeta(field: SchemaField): FieldInfo | null {
  const editor = useEditorCatalog()
  const graphSchema = useGraphSchema()

  if (field.scope === "section")
    return sectionFieldMeta({ schema: graphSchema.data, def: field.def, field: field.field })

  return editor.status === "ready"
    ? nodeFieldMeta(editor.catalog.schemas[field.type], field.path)
    : null
}

/** "Required" or "Optional" beside a field's name, read live from the engine's schema. */
export function FieldRequirement({ field }: { field: SchemaField }) {
  const meta = useFieldMeta(field)

  if (!meta) return null

  return meta.required ? (
    <Badge variant="brand" className="h-5 rounded-xs px-1.5 text-[11px]">
      Required
    </Badge>
  ) : (
    <Badge variant="neutral" className="h-5 rounded-xs px-1.5 text-[11px]">
      Optional
    </Badge>
  )
}

/** Required / default / options / the schema's description, read live from the engine. */
function SchemaMeta({ field }: { field: SchemaField }) {
  const meta = useFieldMeta(field)

  if (!meta) return null

  const parts: { key: string; node: ReactNode }[] = [
    { key: "required", node: meta.required ? "required" : "optional" },
  ]

  if (meta.default !== undefined && meta.default !== null)
    parts.push({
      key: "default",
      node: (
        <>
          default <code className={CODE}>{JSON.stringify(meta.default)}</code>
        </>
      ),
    })

  if (meta.options?.length)
    parts.push({
      key: "options",
      node: (
        <>
          one of{" "}
          {meta.options.map((option, i) => (
            <span key={option}>
              {i > 0 ? ", " : ""}
              <code className={CODE}>{option}</code>
            </span>
          ))}
        </>
      ),
    })

  if (meta.minimum !== undefined) parts.push({ key: "min", node: `at least ${meta.minimum}` })

  if (meta.maximum !== undefined) parts.push({ key: "max", node: `at most ${meta.maximum}` })

  return (
    <details className="group/schema text-sm leading-sm" data-testid="help-schema">
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 text-text-tertiary outline-none hover:text-text-secondary focus-visible:ring-2 focus-visible:ring-blue-100 [&::-webkit-details-marker]:hidden">
        <CaretRightIcon
          aria-hidden="true"
          className="size-3 transition-transform duration-120 ease-out group-open/schema:rotate-90"
        />
        Technical details (for developers)
      </summary>
      <div className="mt-2 flex flex-col gap-1.5 border-l border-border pl-3 text-text-secondary">
        <p>
          {parts.map((part, i) => (
            <span key={part.key}>
              {i > 0 ? " · " : ""}
              {part.node}
            </span>
          ))}
        </p>
        {meta.description ? (
          <p>
            <RichText text={meta.description} />
          </p>
        ) : null}
      </div>
    </details>
  )
}

function Pending({ what }: { what: string }) {
  return <p className={MUTED}>Reading {what} from the engine…</p>
}

function LiveBlock({ source }: { source: LiveSource }) {
  switch (source.what) {
    case "nodeTypes":
      return <LiveNodeTypes />
    case "nodeEdges":
      return <LiveNodeEdges type={source.type} />
    case "unlistedNodeFields":
      return <UnlistedNodeFields type={source.type} />
    case "functions":
      return <LiveFunctions />
    case "filters":
      return <LiveFilters />
    default:
      return unreachable(source)
  }
}

function LiveNodeTypes() {
  const editor = useEditorCatalog()

  if (editor.status !== "ready") return <Pending what="the node types" />

  return (
    <HelpTable head={["Type", "Group", "What it does"]} testId="help-node-types">
      {editor.catalog.nodeTypes.map((t) => {
        const known = isNodeType(t.type)

        return (
          <tr key={t.type}>
            <HelpCell>
              {known ? (
                <HelpTextLink to={{ topic: nodeTopic(t.type) }}>
                  <code className="font-mono">{t.type}</code>
                </HelpTextLink>
              ) : (
                <code className="font-mono text-text">{t.type}</code>
              )}
            </HelpCell>
            <HelpCell>{t.group}</HelpCell>
            <HelpCell>
              {known
                ? plain(resolveRef({ topic: nodeTopic(t.type) })?.topic.summary ?? "")
                : "No guide entry yet."}
            </HelpCell>
          </tr>
        )
      })}
    </HelpTable>
  )
}

interface EdgeTextInput {
  type: string
  label: string
}

function edgeText({ type, label }: EdgeTextInput): string {
  const found = resolveRef(helpRef.edgeLabel({ type, label }))?.entry

  if (!found || found.anchor === "edges") return ""

  const first = found.blocks.find((b) => b.kind === "p")

  return first?.kind === "p" ? first.text : ""
}

function LiveNodeEdges({ type }: { type: string }) {
  const editor = useEditorCatalog()

  if (editor.status !== "ready") return <Pending what="the edge labels" />

  const info = editor.catalog.nodeTypes.find((t) => t.type === type)

  if (!info) return <p className={MUTED}>The engine has no node type {type}.</p>

  const rows: { label: string; kind: string }[] = [
    ...info.required_edges.map((label) => ({ label, kind: "required" })),
    ...info.optional_edges.map((label) => ({ label, kind: "optional" })),
    ...info.optional_edge_prefixes.map((prefix) => ({ label: `${prefix}<…>`, kind: "optional" })),
  ]

  return (
    <HelpTable head={["Edge", "", "Followed when"]} testId="help-live-edges">
      {rows.length === 0 ? (
        <tr>
          <HelpCell colSpan={3}>
            {info.any_label ? "Labels come from the configuration (see above)." : "None: a sink."}
          </HelpCell>
        </tr>
      ) : null}
      {rows.map((row) => (
        <tr key={row.label}>
          <HelpCell>
            <code className="font-mono text-text">{row.label}</code>
          </HelpCell>
          <HelpCell>
            <span className="text-text-tertiary">{row.kind}</span>
          </HelpCell>
          <HelpCell>
            <RichText text={edgeText({ type, label: row.label.replace("<…>", "x") })} />
          </HelpCell>
        </tr>
      ))}
      {info.common_edges.length > 0 && rows.length > 0 ? (
        <tr>
          <HelpCell>
            {info.common_edges.map((c, i) => (
              <span key={c}>
                {i > 0 ? ", " : ""}
                <HelpTextLink to={helpRef.topic({ topic: "edges", anchor: `label.${c}` })}>
                  <code className="font-mono">{c}</code>
                </HelpTextLink>
              </span>
            ))}
          </HelpCell>
          <HelpCell>
            <span className="text-text-tertiary">common</span>
          </HelpCell>
          <HelpCell>Any non-sink node may declare these.</HelpCell>
        </tr>
      ) : null}
    </HelpTable>
  )
}

function isNodeType(type: string): type is NodeTypeName {
  return isOneOf(NODE_TYPES, type)
}

function UnlistedNodeFields({ type }: { type: string }) {
  const editor = useEditorCatalog()

  if (editor.status !== "ready") return <Pending what="the node schema" />

  const documented = new Set(isNodeType(type) ? Object.keys(NODE_HELP[type].fields) : [])
  const extra = Object.keys(editor.catalog.schemas[type]?.properties ?? {}).filter(
    (f) => !COMMON_NODE_KEYS.has(f) && !documented.has(f),
  )

  if (extra.length === 0)
    return <p className={MUTED}>None: every field the engine accepts is described above.</p>

  return (
    <p className={BODY} data-testid="help-unlisted">
      The engine also accepts{" "}
      {extra.map((f, i) => (
        <span key={f}>
          {i > 0 ? ", " : ""}
          <code className={CODE}>{f}</code>
        </span>
      ))}{" "}
      (no guide text yet).
    </p>
  )
}

function LiveFunctions() {
  const editor = useEditorCatalog()

  if (editor.status !== "ready") return <Pending what="the functions" />

  return (
    <HelpTable
      head={["Function", "Arguments", "May be UNKNOWN", "What it returns"]}
      testId="help-functions"
    >
      {editor.catalog.functions.map((f) => {
        const known = lookup(FUNCTION_HELP, f.name)
        const fallback = f.namespace
          ? `Provided by the \`${f.namespace}\` connector.`
          : "No description yet."
        const text = known?.text ?? (f.doc || fallback)

        return (
          <tr key={f.name}>
            <HelpCell>
              <code className="font-mono text-text">{known?.signature ?? f.name}</code>
            </HelpCell>
            <HelpCell>{f.arity}</HelpCell>
            <HelpCell>{f.may_return_unknown ? "yes" : "no"}</HelpCell>
            <HelpCell>
              <RichText text={text} />
            </HelpCell>
          </tr>
        )
      })}
    </HelpTable>
  )
}

function LiveFilters() {
  const filters = useFilters()

  if (!filters.data) return <Pending what="the filters" />

  return (
    <HelpTable head={["Filter", "What it does"]} testId="help-filters">
      {filters.data.map((name) => (
        <tr key={name}>
          <HelpCell>
            <code className="font-mono text-text">{name}</code>
          </HelpCell>
          <HelpCell>
            <RichText text={lookup(FILTER_HELP, name) ?? "No description yet."} />
          </HelpCell>
        </tr>
      ))}
    </HelpTable>
  )
}
