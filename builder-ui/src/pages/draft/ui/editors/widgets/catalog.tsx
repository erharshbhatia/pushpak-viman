/**
 * Widgets whose choices come from the catalog: tools, a pinned subgraph, event sources and
 * early hints, and the graph's endings.
 */

import { useMemo } from "react"

import {
  agentTools,
  documentRefs,
  humanise,
  stringsOf,
  textOf,
  textValue,
  withBind,
} from "@/entities/flow"
import { routes } from "@/shared/config/routes"
import { Checkbox } from "@/shared/ui/checkbox"
import { OptionSelect } from "@/shared/ui/option-select"

import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import { endingChoices, endingCode } from "../../../model/editors/plain/endings"
import type { FieldOf, WidgetProps } from "../../../model/editors/types"
import { hintsFor } from "../../../model/editors/waits/derive"
import {
  bindableInputs,
  systemName,
  toolChoice,
  toolsFor,
} from "../../../model/editors/widgets/tool-choices"
import { InputRows } from "../autofill/InputRows"
import { PickOrName } from "./PickOrName"
import { Combo, testIdOf } from "./simple"
import { ToolPicker } from "./ToolPicker"

/**
 * A connector operation or built-in tool, picked by what it does: READ tools for a
 * lookup, write classes for an action. The info line says which system it uses, what it needs
 * and what it gives back, in the catalog's words.
 */
export function ToolWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"tool">>) {
  const env = useEditorEnv()
  const tools = toolsFor(field.access, env.catalog.tools)
  const choices = useMemo(() => tools.map(toolChoice), [tools])
  const text = textOf(value)
  const tool = env.catalog.tools.find((t) => t.name === text)
  const picked = tool ? toolChoice(tool) : null
  const wrongKind =
    tool &&
    ((field.access === "READ" && tool.op_class !== "READ") ||
      (field.access === "WRITE" && tool.op_class === "READ"))

  return (
    <div>
      <ToolPicker
        id={inputId}
        value={tool ? text : ""}
        choices={choices}
        ariaLabel={field.label}
        testId={testIdOf(path)}
        onPick={(t) => onChange(textValue(t, value))}
      />
      {tool && picked && (
        <div
          className="text-xs leading-xs text-text-tertiary"
          data-testid={`${testIdOf(path)}-info`}
        >
          {picked.description && (
            <div className="tool-picked-description">{picked.description}</div>
          )}
          {tool.op_class === "READ" ? "Reads from" : "Changes something in"}{" "}
          {systemName(tool.package)} · needs{" "}
          {tool.inputs
            .flatMap((i) => (i.required ? [i.title?.trim() || humanise(i.name)] : []))
            .join(", ") || "nothing"}{" "}
          · gives back{" "}
          {tool.output ? humanise(tool.output.split(".").pop() ?? tool.output) : "nothing"}
          {Object.values(tool.readiness).some((r) => r !== "READY")
            ? " · not confirmed live everywhere yet"
            : ""}{" "}
          · {/* New tab: the open draft keeps its unsaved edits. */}
          <a
            href={routes.connections(tool.package)}
            target="_blank"
            rel="noreferrer"
            data-testid={`${testIdOf(path)}-connector`}
          >
            about this connector
          </a>
        </div>
      )}
      {text && !tool && (
        <div className={look.note.warning} data-testid={`${testIdOf(path)}-unknown`}>
          The action picked before is no longer offered by the connected systems; pick another.
        </div>
      )}
      {wrongKind && field.access === "READ" && (
        <div className={look.note.danger}>
          “{picked?.title}” changes something; a lookup can only read. Use an action.
        </div>
      )}
      {wrongKind && field.access === "WRITE" && (
        <div className={look.note.warning}>“{picked?.title}” only reads; use a lookup for it.</div>
      )}
    </div>
  )
}

/**
 * The tools an AGENT may use. A picked tool lists the arguments the workflow fixes for it (`bind`):
 * the ones that say whose data it reads must be fixed, any other may be, and the model fills the rest.
 */
export function ToolListWidget({ field, value, onChange, path }: WidgetProps<FieldOf<"toolList">>) {
  const env = useEditorEnv()
  const selected = agentTools(value)
  const stored = Array.isArray(value) ? value : []
  const tools = toolsFor(field.access, env.catalog.tools)
  const unknown = selected.flatMap(({ name }) => (tools.some((t) => t.name === name) ? [] : [name]))
  const drop = (name: string) => {
    const gone = new Set(selected.flatMap((s) => (s.name === name ? [s.index] : [])))

    return stored.filter((_, index) => !gone.has(index))
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="checks scroll" data-testid={testIdOf(path)}>
        {[...tools.map((t) => t.name), ...new Set(unknown)].map((name) => (
          <label
            key={name}
            title={name}
            className="inline-flex items-center gap-2 text-sm text-text"
          >
            <Checkbox
              checked={selected.some((s) => s.name === name)}
              onCheckedChange={(on) => onChange(on ? [...stored, name] : drop(name))}
            />{" "}
            {tools.find((t) => t.name === name)?.title || <code>{name}</code>}
          </label>
        ))}
      </div>
      {selected.map(({ index, name, bind }) => {
        const inputs = bindableInputs({
          tool: env.catalog.tools.find((t) => t.name === name),
          bind,
        })

        if (inputs.length === 0) return null

        const title = tools.find((t) => t.name === name)?.title || name

        return (
          <section
            key={index}
            aria-label={`Fixed for ${title}`}
            data-testid={`${testIdOf(path)}-bind-${index}`}
            className="flex flex-col gap-1.5"
          >
            <span className="text-sm font-medium text-text">Fixed for “{title}”</span>
            <InputRows
              inputs={inputs}
              value={bind}
              onChange={(next) => onChange(withBind({ value, index, bind: next }))}
              path={[...path, index, "bind"]}
            />
          </section>
        )
      })}
    </div>
  )
}

const GRAPH_REF = /^([a-z][a-z0-9_]*)@([1-9][0-9]*)$/

/** A pinned subgraph `id@version`: graph id, then one of its published versions. */
export function SubgraphWidget({
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"subgraph">>) {
  const env = useEditorEnv()
  const text = textOf(value)
  const match = GRAPH_REF.exec(text)
  const ids = [...new Set(env.catalog.subgraphs.map((s) => s.graph_id))].toSorted()
  const graphId = match?.[1] ?? ""
  const versions = env.catalog.subgraphs.flatMap((s) => (s.graph_id === graphId ? [s.version] : []))
  const pinned = env.catalog.subgraphs.find((s) => s.ref === text)
  const pinnedVersion = match?.[2] ?? ""
  const unpublished = pinnedVersion !== "" && !versions.includes(Number(pinnedVersion))

  return (
    <div>
      <div className="flex items-center gap-2">
        <OptionSelect
          className="flex-1 font-regular"
          id={inputId}
          aria-label="Subgraph"
          value={ids.includes(graphId) ? graphId : ""}
          data-testid={testIdOf(path)}
          onValueChange={(id) => {
            const latest = Math.max(
              0,
              ...env.catalog.subgraphs.flatMap((s) => (s.graph_id === id ? [s.version] : [])),
            )

            onChange(id ? `${id}@${latest}` : textValue("", value))
          }}
          options={[
            { value: "", label: "— ready-made flow —" },
            ...ids.map((id) => ({ value: id, label: id })),
          ]}
        />
        <OptionSelect
          className="w-28 font-regular"
          aria-label="Version"
          value={pinnedVersion}
          disabled={!graphId}
          data-testid={`${testIdOf(path)}-version`}
          onValueChange={(next) => onChange(`${graphId}@${next}`)}
          options={[
            ...(unpublished
              ? [{ value: pinnedVersion, label: `v${pinnedVersion} (not published)` }]
              : []),
            ...versions.map((v) => ({ value: String(v), label: `v${v}` })),
          ]}
        />
      </div>
      {text && !match && (
        <div className={look.note.danger}>a ready-made flow is pinned as id@version</div>
      )}
      {match && !pinned && (
        <div className={look.note.warning}>{text} is not a published subgraph</div>
      )}
      {pinned && (
        <div className="text-xs leading-xs text-text-tertiary">
          {pinned.title} · inputs{" "}
          {pinned.inputs.map((i) => `${i.name}${i.required ? "*" : ""}`).join(", ") || "none"} ·
          outcomes {pinned.outcomes.join(", ")}
        </div>
      )}
    </div>
  )
}

/** An event source to wait on, or a correlation source to register (`ACT.correlate`). */
export function EventSourceWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"eventSource">>) {
  const env = useEditorEnv()
  const names =
    field.role === "wait"
      ? env.catalog.eventSources.flatMap((s) => (s.kind === "AUTHORITATIVE" ? [s.name] : []))
      : [...new Set(env.catalog.eventSources.map((s) => s.correlation_source))]
  const text = textOf(value)
  const source = env.catalog.eventSources.find((s) => s.name === text)

  return (
    <div>
      <Combo
        id={inputId}
        value={text}
        options={names.map((n) => ({ value: n }))}
        placeholder="event source"
        testId={testIdOf(path)}
        onChange={(t) => onChange(textValue(t, value))}
      />
      {text && !names.includes(text) && (
        <div className={look.note.warning}>no event source {text} configured</div>
      )}
      {source && field.role === "wait" && (
        <div className="text-xs leading-xs text-text-tertiary">
          payload: {source.payload_fields.join(", ") || "—"}
        </div>
      )}
    </div>
  )
}

/**
 * Non-authoritative (HINT) sources a wait also listens to; each adds a `hint.<source>` edge.
 * Only the signals of the source the wait waits for are offered.
 */
export function HintListWidget({ value, onChange, path, scope }: WidgetProps<FieldOf<"hintList">>) {
  const env = useEditorEnv()
  const selected = stringsOf(value)
  const source = typeof scope.source === "string" ? scope.source : ""
  const hints = source
    ? hintsFor(env.catalog.eventSources, source)
    : env.catalog.eventSources.flatMap((s) => (s.kind === "HINT" ? [s.name] : []))

  return (
    <div className="checks" data-testid={testIdOf(path)}>
      {[...hints, ...selected.filter((s) => !hints.includes(s))].map((name) => (
        <label key={name} className="inline-flex items-center gap-2 text-sm text-text">
          <Checkbox
            checked={selected.includes(name)}
            onCheckedChange={(on) =>
              onChange(on ? [...selected, name] : selected.filter((s) => s !== name))
            }
          />{" "}
          {humanise(name)}
        </label>
      ))}
      {hints.length === 0 && selected.length === 0 && (
        <span className="text-text-tertiary">none for this source</span>
      )}
    </div>
  )
}

/** A finish step's ending: a dropdown of plain endings; "Another ending…" names a new one in words. */
export function OutcomeWidget({ value, onChange, path, inputId }: WidgetProps<FieldOf<"outcome">>) {
  const env = useEditorEnv()
  const outcomes = documentRefs(env.spec).outcomes
  const text = textOf(value)
  const choices = endingChoices({ spec: env.spec, declared: outcomes, current: text })

  return (
    <div>
      <PickOrName
        id={inputId}
        value={text}
        options={choices.map((c) => ({ value: c.code, label: c.label }))}
        otherLabel="Another ending…"
        placeholder="Name this ending, e.g. Sent to field team"
        testId={testIdOf(path)}
        fromWords={endingCode}
        onChange={(t) => onChange(textValue(t, value))}
      />
      {outcomes.length > 0 && text && !outcomes.includes(text) && (
        <div className={look.note.warning}>
          {humanise(text)} is not one of the endings this flow promises (
          {outcomes.map(humanise).join(", ")})
        </div>
      )}
    </div>
  )
}
