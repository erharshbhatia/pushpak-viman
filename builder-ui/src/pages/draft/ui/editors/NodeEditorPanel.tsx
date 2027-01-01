/**
 * The side panel for the selected node, in plain words and in the order an author thinks:
 *
 * 1. what the node does (its friendly purpose), then its own editor: the message, the answers
 *    or the inputs;
 * 2. "Where it goes": every exit as a fixed plain row (`ExitRows`, or the editor's own rows);
 * 3. "More options", collapsed: "Stop waiting after…" (only where the engine uses a time limit:
 *    FETCH, ACT, WAIT_EVENT — elsewhere only while one is set, so it can be removed), the
 *    "run only if" condition as one sentence (never on a finish), a note for the team, the
 *    type's rarely needed fields, and any keys no editor knows (kept as they are).
 *
 * It reads the node's config from its canvas properties (`nodeConfigOf`) and writes every
 * change back the same way (`nodePropertiesOf`), so what it writes is what a save stores, and
 * unknown keys survive.
 */
import { CaretRightIcon, FlagIcon, XIcon } from "@phosphor-icons/react"
import { useId, useMemo } from "react"

import { friendlyOf, nodeConfigOf, nodePropertiesOf, TITLE_PROPERTY } from "@/entities/flow"
import { ExitTagsProvider, type SideExtras } from "@/features/flow-canvas"
import { HelpLink, helpRef } from "@/features/help"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { followName } from "../../model/editors/autofill/follow-name"
import { labelOptions } from "../../model/editors/edges/labels"
import * as look from "../../model/editors/look"

import "./panels.css"
import type { EditorEnv, FieldDef, NodePanelData } from "../../model/editors/types"
import { nodeDiagnostics } from "../../model/graph/session"
import { GuardSection } from "./edges/GuardSection"
import { EditorEnvProvider } from "./env"
import { ExitRows } from "./exits/ExitRows"
import { FieldsForm } from "./FieldsForm"
import { DeleteNode } from "./inline/DeleteNode"
import { RenameNode } from "./inline/RenameNode"
import { editorFor } from "./registry"

/** Keys the panel itself edits (or the canvas draws) besides the type's fields. */
const COMMON_KEYS = new Set(["type", "edges", "description", "timeout", "guard", TITLE_PROPERTY])
/** Node types whose `timeout` the engine uses (`USES_TIMEOUT`; V022 warns elsewhere). */
const USES_TIMEOUT = new Set(["ACT", "FETCH", "WAIT_EVENT"])

const NO_TAGS: ReadonlyMap<string, readonly never[]> = new Map()

/** Whether More options is open: it stays as the author left it from node to node. */
let moreOpen = false

/**
 * Each item with a key from `keyOf`; a repeat of the same key gets `#2`, `#3`… (a step can reach
 * this one by two branches of one exit, which read the same).
 */
function keyedRows<T>(items: readonly T[], keyOf: (item: T) => string): { key: string; item: T }[] {
  const seen = new Map<string, number>()

  return items.map((item) => {
    const base = keyOf(item)
    const count = (seen.get(base) ?? 0) + 1

    seen.set(base, count)

    return { key: count === 1 ? base : `${base}#${count}`, item }
  })
}

function usesTimeout(type: string, traits: readonly string[]): boolean {
  return traits.includes("uses_timeout") || USES_TIMEOUT.has(type)
}

/** What the step panel needs, and the draft's side column. */
export interface NodeEditorPanelProps extends NodePanelData {
  /** The draft's side column: the canvas's facts about the step, composed into this panel. */
  side?: SideExtras
}

/** The step panel: header, the node type's editor, its ways out and more options. */
export function NodeEditorPanel(props: NodeEditorPanelProps) {
  const stageId = useId()
  const { canvasId, type, properties, isNew, plan, labels, targets, catalog, spec } = props
  const nodeId = properties.label || canvasId
  const definition = editorFor(type)
  const config = useMemo(() => nodeConfigOf(properties, plan).config, [properties, plan])
  const env: EditorEnv = useMemo(() => {
    const next: EditorEnv = {
      graphId: props.graphId,
      spec,
      catalog,
      nodeId,
      nodeType: type,
      diagnostics: nodeDiagnostics(props.diagnostics, nodeId),
      checkExpression: props.checkExpression,
      checkTemplate: props.checkTemplate,
      inline: props.inline,
    }

    if (props.documentId) next.documentId = props.documentId

    if (props.nameOf) next.nameOf = props.nameOf

    return next
  }, [
    props.nameOf,
    props.graphId,
    spec,
    catalog,
    nodeId,
    props.documentId,
    type,
    props.diagnostics,
    props.checkExpression,
    props.checkTemplate,
    props.inline,
  ])

  const write = (next: JsonObject, label = properties.label) =>
    props.onProperties(nodePropertiesOf({ id: label, config: next, plan }))

  const schema = catalog.schemas[type]
  const covered = new Set([
    ...COMMON_KEYS,
    ...(definition?.fields.map((f) => String(f.path[0])) ?? []),
  ])
  const unknown = Object.entries(config).filter(
    ([key]) => !covered.has(key) && !(schema?.properties && key in schema.properties),
  )
  const info = catalog.nodeTypes.find((t) => t.type === type)
  const traits = info?.traits ?? []
  const sink = traits.includes("sink")
  // WAIT_EVENT and AGENT ask for their time limit in their own forms.
  const timeoutHere =
    !definition?.requiredCommon?.includes("timeout") &&
    !definition?.fields.some((f) => f.path[0] === "timeout") &&
    (usesTimeout(type, traits) || (config.timeout !== undefined && config.timeout !== null))
  const common: FieldDef[] = [
    ...(timeoutHere
      ? [
          {
            kind: "duration",
            path: ["timeout"],
            label: "Stop waiting after…",
            help: usesTimeout(type, traits)
              ? "If the system has not answered by then, the step takes its “If time runs out” way out."
              : "This kind of step does not use a time limit; remove it.",
          } satisfies FieldDef,
        ]
      : []),
    {
      kind: "longtext",
      path: ["description"],
      label: "Note for your team (optional)",
      help: "Shown in the builder only.",
    },
  ]
  const advanced = (definition?.fields ?? []).filter((f) => f.advanced)
  const used = labels.map((g) => g.label)
  const allowed = labelOptions({
    type,
    config,
    usedLabels: used,
    nodeTypes: catalog.nodeTypes,
    subgraphs: catalog.subgraphs,
    definition,
  })
  const Routing = definition?.routing
  const Exits = definition?.Exits
  const name = typeof properties[TITLE_PROPERTY] === "string" ? properties[TITLE_PROPERTY] : ""
  // What the node is called while the author has typed no name: what it does.
  const shownName =
    name.trim() || props.nameOf?.(canvasId) || props.nameOf?.(nodeId) || friendlyOf(type).title
  const side = props.side
  const edgeAccess = { labels, onEdges: props.onEdges, targets }
  // A rename carries what the step derives from its name: the value it saves and its duplicate
  // key, while they are still the automatic ones (`model/editors/autofill/follow-name.ts`).
  const rename = (typed: string) => {
    const inline = props.inline
    const followed = inline ? followName({ nodeId, config, spec, from: name, to: typed }) : null

    if (!inline || !followed || followed.config === config) {
      props.onProperties({ ...properties, [TITLE_PROPERTY]: typed })

      return
    }

    if (followed.spec !== spec) {
      inline.editSpec(
        (current) => followName({ nodeId, config, spec: current, from: name, to: typed }).spec,
      )
    }

    props.onProperties({
      ...nodePropertiesOf({ id: properties.label, config: followed.config, plan }),
      [TITLE_PROPERTY]: typed,
    })
  }

  const deleteStep = (
    <DeleteNode
      nodeId={shownName}
      canvasId={canvasId}
      incoming={props.incoming ?? []}
      targets={targets}
      onDelete={props.onDelete}
    />
  )

  return (
    <EditorEnvProvider env={env}>
      <ExitTagsProvider value={side?.tags ?? NO_TAGS}>
        <aside
          // The canvas SDK sets every element's font from this variable; the panel uses the
          // console's.
          className="node-panel legacy-kit flex flex-col bg-surface font-sans text-sm leading-sm text-text [--wb-font-family:var(--font-sans)]"
          data-testid="node-panel"
          data-node-id={nodeId}
          aria-label={`Step ${shownName}`}
        >
          <header className="node-panel-header flex flex-col gap-2.5 px-4.5 pt-4 pb-3.5">
            <div className="flex items-start gap-3">
              {side ? (
                <span
                  className={cn(
                    side.tone,
                    "grid size-9 shrink-0 place-items-center rounded-lg border-[1.4px] border-(--accent) bg-(--soft) text-(--accent)",
                  )}
                >
                  {side.icon}
                </span>
              ) : null}
              <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                <div className="flex flex-wrap items-center gap-1.5 text-xs leading-xs text-text-tertiary">
                  <span
                    className="font-semibold text-text-secondary"
                    data-testid="node-friendly-title"
                  >
                    {friendlyOf(type).title}
                  </span>
                  {side?.badges.map((badge) => (
                    <span
                      key={badge}
                      className="rounded-full border border-border bg-subtle px-1.5 text-[11px] leading-4 font-medium text-text-secondary"
                    >
                      {badge}
                    </span>
                  ))}
                  <HelpLink
                    to={helpRef.node({ type })}
                    label={friendlyOf(type).title}
                    testId="help-node-type"
                  />
                </div>
                {/* The node's name (`title`): free words, and the only name shown.
                  Until the author types one it reads as what the node does (the placeholder); the
                  id is generated on save (`assignIds`) and lives under More options › For developers. */}
                <label className="node-name" htmlFor={`node-name-${canvasId}`}>
                  <span className="sr-only">Name</span>
                  <Input
                    id={`node-name-${canvasId}`}
                    value={name}
                    className="text-[15px] font-semibold"
                    data-testid="node-name"
                    placeholder={shownName}
                    aria-label="Step name"
                    title="Rename this step: type its name"
                    onChange={(e) => rename(e.target.value)}
                  />
                </label>
              </div>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Close editor"
                onClick={props.onClose}
              >
                <XIcon aria-hidden="true" />
              </Button>
            </div>
            {definition ? (
              <div className={cn("flex flex-col gap-2", side ? "pl-12" : "")}>
                <p className="m-0 text-sm leading-5 text-text-secondary" data-testid="node-purpose">
                  {side?.summary || friendlyOf(type).purpose}
                </p>
                {side?.notes.map((n) => (
                  <p
                    key={n}
                    className="m-0 rounded-md bg-subtle px-2.5 py-2 text-xs leading-[17px] text-text-secondary"
                  >
                    {n}
                  </p>
                ))}
              </div>
            ) : (
              <p className={cn(look.note.danger, "m-0")}>No editor for {type}.</p>
            )}
          </header>
          {definition && (
            <section className={look.section} data-testid={`editor-${type}`}>
              {Routing ? (
                <Routing
                  nodeId={nodeId}
                  config={config}
                  onConfig={(next) => write(next)}
                  labels={labels}
                  onEdges={props.onEdges}
                  targets={targets}
                />
              ) : (
                <definition.Component
                  nodeId={nodeId}
                  config={config}
                  onChange={(next) => write(next)}
                  edges={edgeAccess}
                />
              )}
            </section>
          )}
          {!Routing && sink ? (
            <p
              className="mx-4.5 mt-0 mb-4 flex items-center gap-2 rounded-md bg-subtle px-3 py-2.5 text-sm text-text-secondary"
              data-testid="node-sink"
            >
              <FlagIcon aria-hidden="true" className="size-3.5 shrink-0 text-text-tertiary" />
              The conversation flow ends here.
            </p>
          ) : null}
          {!Routing && !sink && (allowed.length > 0 || labels.length > 0) ? (
            <section className={look.section} data-testid="node-exits">
              <h3 className={cn(look.label, "m-0 flex items-center gap-1.5")}>
                {side ? "What happens next" : "Where it goes"}{" "}
                <HelpLink
                  to={helpRef.node({ type, anchor: "edges" })}
                  label="where it goes"
                  testId="help-node-edges"
                />
              </h3>
              {Exits ? (
                <Exits
                  nodeId={nodeId}
                  config={config}
                  onConfig={(next) => write(next)}
                  {...edgeAccess}
                />
              ) : (
                <ExitRows
                  nodeId={nodeId}
                  config={config}
                  labels={labels}
                  onEdges={props.onEdges}
                  targets={targets}
                  allowed={allowed}
                />
              )}
            </section>
          ) : null}
          {side && side.reachedFrom.length > 0 && (
            <details className="group/reached border-t border-border" data-testid="reached-from">
              <summary className={look.foldSummary}>
                <CaretRightIcon
                  aria-hidden="true"
                  className="size-3 text-text-tertiary transition-transform duration-120 ease-out group-open/reached:rotate-90"
                />
                Reached from{" "}
                {side.reachedFrom.length === 1 ? "1 step" : `${side.reachedFrom.length} steps`}
              </summary>
              <ul className="m-0 flex list-none flex-col gap-1 px-4.5 pb-3 pl-9.5">
                {keyedRows(side.reachedFrom, (r) => `${r.stepId}-${r.words}`).map(
                  ({ key, item: r }) => (
                    <li key={key} className="text-sm leading-5">
                      <Button variant="link" size="sm" onClick={() => side.onSelect(r.stepId)}>
                        {r.name}
                      </Button>{" "}
                      <span className="text-xs text-text-tertiary">· {r.words}</span>
                    </li>
                  ),
                )}
              </ul>
            </details>
          )}
          <details
            className="more-options group/more border-t border-border"
            data-testid="more-options"
            open={moreOpen}
            onToggle={(e) => {
              moreOpen = e.currentTarget.open
            }}
          >
            <summary className={cn(look.foldSummary, "group-open/more:text-text")}>
              <CaretRightIcon
                aria-hidden="true"
                className="size-3 text-text-tertiary transition-transform duration-120 ease-out group-open/more:rotate-90"
              />
              More options
            </summary>
            <div className="flex flex-col gap-4.5 px-4.5 pt-1.5 pb-4.5">
              <FieldsForm
                fields={common}
                scope={config}
                onChange={(next) => write(next)}
                base={[]}
              />
              {!sink && (
                <GuardSection
                  nodeId={nodeId}
                  config={config}
                  labels={labels}
                  targets={targets}
                  onConfig={(next) => write(next)}
                  onEdges={props.onEdges}
                />
              )}
              {advanced.length > 0 && (
                <FieldsForm
                  fields={advanced}
                  scope={config}
                  onChange={(next) => write(next)}
                  base={[]}
                />
              )}
              {side?.stage || side?.start ? (
                <div className="flex flex-wrap items-end gap-2.5">
                  {side.stage && (
                    <label htmlFor={stageId} className="flex min-w-0 flex-1 flex-col gap-1.5">
                      <span className="text-xs leading-xs font-medium text-text-secondary">
                        Move to stage…
                      </span>
                      <OptionSelect
                        id={stageId}
                        className="w-full font-regular"
                        data-testid="drawer-stage"
                        aria-label="Move to stage"
                        value={side.stage.current}
                        onValueChange={(next) => side.stage?.move(next)}
                        options={side.stage.options.map((o) => ({ value: o.id, label: o.title }))}
                      />
                    </label>
                  )}
                  {side.start &&
                    (side.start.isStart ? (
                      <span
                        className="flex h-8 items-center rounded-full border border-success-border bg-success-bg px-3 text-xs font-medium text-success-text"
                        data-testid="drawer-is-start"
                      >
                        ▶ The start
                      </span>
                    ) : (
                      <Button
                        variant="outline"
                        size="sm"
                        data-testid="drawer-make-start"
                        onClick={side.start.make}
                      >
                        Make this the start
                      </Button>
                    ))}
                </div>
              ) : null}
              {!isNew && props.onRename && (
                <details className="rounded-md bg-subtle px-3 py-2.5" data-testid="node-developer">
                  <summary className="cursor-pointer text-xs leading-xs font-semibold text-text-secondary">
                    For developers
                  </summary>
                  <div className="mt-2 text-xs leading-xs text-text-tertiary">
                    Internal id (used by imports, tests and traces):{" "}
                    <RenameNode
                      nodeId={nodeId}
                      taken={targets.flatMap((t) => {
                        const id = t.nodeId ?? t.id

                        return id === nodeId ? [] : [id]
                      })}
                      onRename={props.onRename}
                    />
                  </div>
                </details>
              )}
              {unknown.length > 0 && (
                <section className="flex flex-col gap-1.5">
                  <h3 className={cn(look.label, "m-0")}>Other fields (kept as they are)</h3>
                  <dl className="m-0 flex flex-col gap-1 text-xs">
                    {unknown.map(([key, value]) => (
                      <div key={key} className="flex flex-wrap gap-2">
                        <dt>
                          <code className="font-mono">{key}</code>
                        </dt>
                        <dd>
                          <code className="font-mono text-text-secondary">
                            {JSON.stringify(value)}
                          </code>
                        </dd>
                      </div>
                    ))}
                  </dl>
                </section>
              )}
              {side && <div className="border-t border-border pt-4">{deleteStep}</div>}
            </div>
          </details>
          {!side && <footer className="border-t border-border px-4.5 py-3.5">{deleteStep}</footer>}
        </aside>
      </ExitTagsProvider>
    </EditorEnvProvider>
  )
}
