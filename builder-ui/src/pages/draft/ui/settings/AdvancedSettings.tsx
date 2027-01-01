/**
 * Settings → Advanced: everything an author does not need, collapsed. What
 * the system works out (the id, who starts it, the systems it talks to, where it starts) is
 * read only; saved information, types, prompts and policies are read-only summaries that link
 * to the canvas node that makes them, with an "Edit here" switch for developers; params,
 * messages, the interface and the rest stay editable.
 */
import { useState, type ReactNode } from "react"
import { Link } from "react-router-dom"

import {
  declaredConnectors,
  entryOf,
  startedBy,
  humanizeId as humanize,
  isOwnSlot,
  ownResultWords,
  mapSection,
  specNode,
  specHeader,
} from "@/entities/flow"
import { derivedInterface } from "@/pages/draft/model/graph/part-interface"
import { routes } from "@/shared/config/routes"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { nodesSaving, nodesUsingPolicy, nodesUsingPrompt } from "../../model/settings/usage"
import { ContextPanel, InterfacePanel, TypesPanel } from "./panels/DataPanels"
import { DefaultsPanel, ParamsPanel, PromptsPanel, RequiresPanel } from "./panels/GeneralPanels"
import { PoliciesPanel } from "./panels/PoliciesPanel"
import type { PanelProps } from "./panels/props"
import { ResponsesPanel } from "./panels/ResponsesPanel"

/** Settings → Advanced: the developer facts and editors, collapsed. */
export function AdvancedSettings(props: PanelProps & { unknownKeys: readonly string[] }) {
  const { spec, scope, unknownKeys } = props
  const header = specHeader(spec)
  const connectors = declaredConnectors(spec)
  const entry = entryOf(spec)
  const root = scope.kind === "ROOT"

  return (
    <details className="settings-advanced" data-testid="settings-advanced">
      <summary>Advanced (for developers)</summary>
      <dl className="settings-facts" data-testid="settings-facts">
        <dt>Workflow id</dt>
        <dd>
          <code data-testid="settings-graph-id">{header.id ?? scope.graphId}</code>
        </dd>
        <dt>Who starts it</dt>
        <dd>{startedBy(scope.kind)}</dd>
        <dt>Systems it talks to</dt>
        <dd data-testid="settings-connectors">
          {connectors.length > 0 ? connectors.map((c) => <code key={c}>{c} </code>) : "none"}{" "}
          <span className="muted text-text-tertiary">
            (worked out from the actions and information it uses)
          </span>
        </dd>
        <dt>Starts at</dt>
        <dd data-testid="settings-entry">
          {entry ? (scope.nodeNames[entry] ?? humanize(entry)) : "the first card you place"}{" "}
          <span className="muted text-text-tertiary">
            (use “Make this the start” on a card to change it)
          </span>
        </dd>
      </dl>
      {unknownKeys.length > 0 && (
        <p className="settings-help" data-testid="settings-unknown">
          Kept as they are:{" "}
          {unknownKeys.map((k) => (
            <code key={k}>{k} </code>
          ))}
        </p>
      )}
      {/* A reusable part runs for whoever its workflow runs for. */}
      {root && (
        <Section title="Who can use it" testId="advanced-requires">
          <RequiresPanel {...props} />
        </Section>
      )}
      {root && (
        <Section title="When the customer stops replying" testId="advanced-defaults">
          <DefaultsPanel {...props} />
        </Section>
      )}
      {!root && (
        <Summary
          title="What other workflows pass in and get back"
          testId="advanced-interface"
          editor={<InterfacePanel {...props} />}
        >
          <PartInterface spec={spec} />
        </Summary>
      )}
      <Section title={`Messages (${count(spec, "responses")})`} testId="advanced-responses">
        <ResponsesPanel {...props} />
      </Section>
      <Section
        title={`Shared numbers and settings (${count(spec, "params")})`}
        testId="advanced-params"
      >
        <ParamsPanel {...props} />
      </Section>
      <Summary
        title={`Information this workflow keeps (${count(spec, "context")})`}
        testId="advanced-context"
        editor={<ContextPanel {...props} />}
      >
        <UsageList
          names={Object.keys(mapSection(spec, "context"))}
          usedBy={(name) => nodesSaving(spec, name)}
          labelOf={(name) => savedLabel({ spec, slot: name, nodeNames: props.scope.nodeNames })}
          verb="saved by"
          {...props}
        />
      </Summary>
      <Summary
        title={`Types (${count(spec, "types")})`}
        testId="advanced-types"
        editor={<TypesPanel {...props} />}
      >
        <ul className="settings-summary">
          {Object.entries(mapSection(spec, "types")).map(([name, raw]) => (
            <li key={name}>
              {name}: {Object.keys(asObject(asObject(raw).fields)).length} fields
            </li>
          ))}
        </ul>
      </Summary>
      <Summary
        title={`AI instructions (${count(spec, "prompts")})`}
        testId="advanced-prompts"
        editor={<PromptsPanel {...props} />}
      >
        <UsageList
          names={Object.keys(mapSection(spec, "prompts"))}
          usedBy={(name) => nodesUsingPrompt(spec, name)}
          verb="used by"
          {...props}
        />
      </Summary>
      <Summary
        title={`Rules tables (${count(spec, "policies")})`}
        testId="advanced-policies"
        editor={<PoliciesPanel {...props} />}
      >
        <UsageList
          names={Object.keys(mapSection(spec, "policies"))}
          usedBy={(name) => nodesUsingPolicy(spec, name)}
          verb="used by"
          {...props}
        />
      </Summary>
    </details>
  )
}

/**
 * A reusable part's interface in words, worked out from its cards: what
 * it needs, what it gives back and how it can end. No codes, no types.
 */
export function PartInterface({ spec }: { spec: JsonObject }) {
  const iface = derivedInterface(spec)
  const inputs = humanNames(iface.inputs)
  const outputs = humanNames(iface.outputs)
  const outcomes = Array.isArray(iface.outcomes)
    ? iface.outcomes.flatMap((o) => (typeof o === "string" ? [humanize(o)] : []))
    : []

  return (
    <dl className="settings-facts" data-testid="part-interface">
      <dt>It needs</dt>
      <dd data-testid="part-inputs">{list(inputs, "nothing")}</dd>
      <dt>It gives back</dt>
      <dd data-testid="part-outputs">{list(outputs, "nothing")}</dd>
      <dt>It can end as</dt>
      <dd data-testid="part-outcomes">
        {list(outcomes, "add a Finish card: its ending is what callers see")}
      </dd>
      <dd className="muted text-text-tertiary">
        Worked out from its cards: a Finish card adds an ending, and what it returns.
      </dd>
    </dl>
  )
}

/** The keys of a map in words. */
function humanNames(value: JsonValue | undefined): string[] {
  return Object.keys(asObject(value)).map(humanize)
}

/** The items joined with commas, or `none` when there are none. */
function list(items: string[], none: string): string {
  return items.length > 0 ? items.join(", ") : none
}

function count(spec: JsonObject, key: string): number {
  return Object.keys(mapSection(spec, key)).length
}

function Section({
  title,
  testId,
  children,
}: {
  title: string
  testId: string
  children: ReactNode
}) {
  return (
    <details className="settings-subsection" data-testid={testId}>
      <summary>{title}</summary>
      {children}
    </details>
  )
}

/** A read-only summary with an "Edit here" switch that opens the full editor (developers). */
function Summary({
  title,
  testId,
  editor,
  children,
}: {
  title: string
  testId: string
  editor: ReactNode
  children: ReactNode
}) {
  const [editing, setEditing] = useState(false)

  return (
    <details className="settings-subsection" data-testid={testId}>
      <summary>{title}</summary>
      {editing ? editor : children}
      <Button
        variant="link"
        size="sm"
        data-testid={`${testId}-edit`}
        onClick={() => setEditing((open) => !open)}
      >
        {editing ? "Show the summary" : "Edit here"}
      </Button>
    </details>
  )
}

interface SavedLabelInput {
  spec: JsonObject
  slot: string
  nodeNames: Readonly<Record<string, string>>
}

/**
 * What a saved value is called: a value a node saves under its own name
 * (`ctx.collect_1`) is "The answer to ‘<its name>’" / "The result of ‘<its name>’"; any other
 * reads as words.
 */
function savedLabel({ spec, slot, nodeNames }: SavedLabelInput): string {
  const savers = nodesSaving(spec, slot)
  const saver = savers.length === 1 ? defined(savers[0], "savers[0]") : null

  if (saver && isOwnSlot({ slot, nodeId: saver })) {
    const words = ownResultWords(specNode(spec, saver)?.type ?? "")
    const name = nodeNames[saver] ?? "a step"

    return words === "the answer" ? `The answer to ‘${name}’` : `The result of ‘${name}’`
  }

  return humanize(slot)
}

/** Each name with the nodes that use it, linked to the node on the canvas. */
function UsageList({
  names,
  usedBy,
  verb,
  scope,
  labelOf = humanize,
}: PanelProps & {
  names: readonly string[]
  usedBy: (name: string) => string[]
  verb: string
  labelOf?: (name: string) => string
}) {
  if (names.length === 0)
    return (
      <p className="muted text-text-tertiary">
        None yet: the canvas adds these when a card needs them.
      </p>
    )

  return (
    <ul className="settings-summary">
      {names.map((name) => {
        const nodes = usedBy(name)

        return (
          <li key={name}>
            {labelOf(name)}{" "}
            {nodes.length > 0 ? (
              <span className="muted text-text-tertiary">
                {verb}{" "}
                {nodes.map((id, i) => (
                  <span key={id}>
                    {i > 0 ? ", " : ""}
                    <Link to={`${routes.draft(scope.graphId)}?focus=${encodeURIComponent(id)}`}>
                      {scope.nodeNames[id] ?? humanize(id)}
                    </Link>
                  </span>
                ))}{" "}
                (edit on the canvas)
              </span>
            ) : (
              <span className="muted text-text-tertiary">not used on the canvas</span>
            )}
          </li>
        )
      })}
    </ul>
  )
}
