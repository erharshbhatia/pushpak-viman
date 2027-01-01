/**
 * A BRANCH routed by the value of a field: every value of a set as a row, or typed cases for
 * text and numbers, with "Anything else" for the rest.
 */
import { XIcon } from "@phosphor-icons/react"
import { useMemo, useState } from "react"

import {
  celValue,
  textOf,
  setAt,
  addLabel,
  removeLabel,
  type OutgoingLabel,
  PlainDiagnostic,
} from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"

import {
  fieldEntry,
  fieldLabel,
  fieldType,
  fixedValues,
  parseFieldPath,
  typeHint,
  typeKind,
} from "../../../model/conditions"
import {
  caseLabels,
  caseMismatch,
  caseValueProblem,
  coversAll,
  DEFAULT_CASE,
  renameCase,
  routeLabel,
  routeRemaining,
  targetOf,
  withCoveredDefault,
} from "../../../model/editors/edges/branch-model"
import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import { useWordedScope } from "../../../model/editors/scope"
import type { EdgeTargetOption, RoutingEditorProps } from "../../../model/editors/types"
import { diagnosticsUnder } from "../../../model/graph/session"
import { FieldPicker } from "../../conditions/FieldPicker"
import { CelInput } from "../widgets/CelInput"
import { TargetSelect } from "./EdgesEditor"

/** The value mode: the field to route by and a row per value or case. */
export function ValueView({
  nodeId,
  config,
  onConfig,
  labels,
  onEdges,
  targets,
}: RoutingEditorProps) {
  const env = useEditorEnv()
  // In the catalog's words, on this path: a split routes by a value with a set of
  // values, or by a text or a number; records, lists and times can't name a route.
  const scope = useWordedScope()
  const fields = useMemo(
    () => scope.filter((f) => ["enum", "bool", "string", "number"].includes(typeKind(f.type))),
    [scope],
  )
  const switchText = textOf(config.switch)
  const path = switchText.trim() === "" ? "" : parseFieldPath(switchText)
  const [asExpression, setAsExpression] = useState(false)
  const type = path ? fieldType(scope, path) : null
  const entry = path ? fieldEntry(scope, path) : null
  const words = entry?.label ?? (path ? fieldLabel(path) : "")
  const fixed = path ? fixedValues(type) : null
  const kind = typeKind(type)
  const setSwitch = (text: string) =>
    onConfig(setAt({ root: config, path: ["switch"], value: celValue(text, config.switch) }))
  // "— pick a field —" does not clear the field (that is the mode radio's job, with a confirmation).
  const pickField = (picked: string) => {
    if (picked !== "") setSwitch(picked)
  }
  const found = diagnosticsUnder(env.diagnostics, "switch")

  let field

  if (asExpression) {
    field = (
      <>
        <CelInput
          id={`switch-${nodeId}`}
          value={switchText}
          onChange={setSwitch}
          yamlPath={`nodes.${nodeId}.switch`}
          placeholder="an expression whose value names the route"
          testId="field-switch"
        />
        <Button
          variant="link"
          size="sm"
          data-testid="branch-switch-use-picker"
          disabled={switchText.trim() !== "" && parseFieldPath(switchText) === null}
          title={
            switchText.trim() !== "" && parseFieldPath(switchText) === null
              ? "This expression is not a plain field"
              : undefined
          }
          onClick={() => setAsExpression(false)}
        >
          Pick a field instead
        </Button>
      </>
    )
  } else if (path === null) {
    field = (
      <div className="condition custom" data-testid="branch-switch-custom">
        <div className="condition-custom-head">
          <span className="badge">custom expression</span>
          <Button
            variant="link"
            size="sm"
            data-testid="branch-switch-edit-expression"
            onClick={() => setAsExpression(true)}
          >
            Edit as expression
          </Button>
        </div>
        <code className="condition-code">{switchText}</code>
      </div>
    )
  } else {
    field = (
      <div className="row flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <FieldPicker
          value={path}
          fields={fields}
          label="route by the value of"
          testId="branch-switch-field"
          onChange={pickField}
        />
        <Button
          variant="link"
          size="sm"
          data-testid="branch-switch-edit-expression"
          onClick={() => setAsExpression(true)}
        >
          Edit as expression
        </Button>
      </div>
    )
  }

  return (
    <div className="branch-cases" data-testid="branch-value">
      <div className="field">
        <div className="field-head">
          <span className="field-label">Field</span>
          <HelpLink
            to={helpRef.topic({ topic: TOPICS.edges, anchor: "switch" })}
            label="route by value"
            testId="help-branch-switch"
          />
        </div>
        {field}
        {path && (
          <div className="text-text-tertiary" data-testid="branch-switch-type">
            {words}: {typeHint(type)}
          </div>
        )}
        {found.map((d) => (
          <div
            key={`${d.code}:${d.yaml_path}:${d.message}`}
            className={`check ${d.severity === "error" ? "error" : "warn"}`}
          >
            <PlainDiagnostic d={d} />
          </div>
        ))}
      </div>
      {switchText.trim() === "" ? (
        <p className="text-text-tertiary">Pick the field whose value decides the route.</p>
      ) : null}
      {switchText.trim() !== "" && fixed ? (
        <FixedCases
          labels={labels}
          onEdges={onEdges}
          targets={targets}
          values={fixed}
          valueLabels={entry?.valueLabels ?? {}}
          field={words || "the field"}
        />
      ) : null}
      {switchText.trim() !== "" && fixed === null ? (
        <TypedCases
          labels={labels}
          onEdges={onEdges}
          targets={targets}
          kind={kind === "number" ? "whole number" : "text"}
          note={
            kind === "string" || kind === "number" || kind === "unknown"
              ? null
              : `${typeHint(type)} has no set of values to route by; pick a field that is one of a set of values, yes/no, text or a whole number`
          }
        />
      ) : null}
    </div>
  )
}

interface CasesProps {
  labels: OutgoingLabel[]
  onEdges: (labels: OutgoingLabel[]) => void
  targets: readonly EdgeTargetOption[]
}

function DefaultRow({
  labels,
  onEdges,
  targets,
  covered = false,
}: CasesProps & { covered?: boolean }) {
  const to = targetOf(labels, DEFAULT_CASE)

  return (
    <tr data-testid="branch-case-default">
      <td>Anything else{covered ? " (optional)" : ""}</td>
      <td>
        <TargetSelect
          label="anything else target"
          value={to}
          targets={targets}
          testId="branch-case-default-target"
          onChange={(next) => onEdges(routeLabel({ labels, label: DEFAULT_CASE, to: next }))}
        />
        {to === "" && !covered && (
          <div className={look.note.danger}>Pick where any other value goes (required).</div>
        )}
        {covered && (
          <div
            className="text-xs leading-xs text-text-tertiary"
            data-testid="branch-case-default-covered"
          >
            Every value has its own way, so nothing else can come.
          </div>
        )}
      </td>
      <td />
    </tr>
  )
}

function GuardedNote({ group }: { group: OutgoingLabel | undefined }) {
  if (!group || group.targets.length <= 1) return null

  return (
    <span className="text-text-tertiary">
      {" "}
      (+{group.targets.length - 1} guarded targets, kept as stored)
    </span>
  )
}

function FixedCases({
  labels,
  onEdges,
  targets,
  values,
  valueLabels,
  field,
}: CasesProps & {
  values: string[]
  valueLabels: Readonly<Record<string, string>>
  field: string
}) {
  const named = (value: string) => valueLabels[value] ?? value
  const cases = caseLabels(labels)
  const unrouted = values.filter((v) => !labels.some((g) => g.label === v))
  const stray = cases.filter((g) => !values.includes(g.label))
  const [remainingTo, setRemainingTo] = useState("")

  return (
    <>
      <table className="branch-case-table" data-testid="branch-cases">
        <tbody>
          {values.map((value) => (
            <tr key={value} data-testid={`branch-case-${value}`}>
              <td className="branch-case-name" data-testid={`branch-case-${value}-name`}>
                {named(value)} →
              </td>
              <td>
                <TargetSelect
                  label={`${value} target`}
                  value={targetOf(labels, value)}
                  targets={targets}
                  emptyLabel="— anything else —"
                  testId={`branch-case-${value}-target`}
                  onChange={(to) =>
                    onEdges(withCoveredDefault(routeLabel({ labels, label: value, to }), values))
                  }
                />
                <GuardedNote group={labels.find((g) => g.label === value)} />
              </td>
              <td />
            </tr>
          ))}
          {stray.map((group) => (
            <tr key={group.label} data-testid={`branch-case-${group.label}`}>
              <td>
                <code>{group.label}</code> →
              </td>
              <td>
                <TargetSelect
                  label={`${group.label} target`}
                  value={group.targets[0]?.to ?? ""}
                  targets={targets}
                  testId={`branch-case-${group.label}-target`}
                  onChange={(to) => onEdges(routeLabel({ labels, label: group.label, to }))}
                />
                <div className={look.note.danger} data-testid={`branch-case-${group.label}-error`}>
                  “{group.label}”{" "}
                  {caseMismatch({ value: group.label, fixed: values.map(named), field })}
                </div>
              </td>
              <td>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Remove case ${group.label}`}
                  onClick={() => onEdges(removeLabel(labels, group.label))}
                >
                  <XIcon aria-hidden="true" />
                </Button>
              </td>
            </tr>
          ))}
          <DefaultRow
            labels={labels}
            onEdges={onEdges}
            targets={targets}
            covered={coversAll(labels, values)}
          />
        </tbody>
      </table>
      {unrouted.length > 0 && (
        <div
          className="row flex flex-wrap items-center gap-x-2 gap-y-1.5"
          data-testid="branch-remaining"
        >
          <span>+ all remaining values ({unrouted.map(named).join(", ")}) go to</span>
          <TargetSelect
            label="remaining values target"
            value={remainingTo}
            targets={targets}
            testId="branch-remaining-target"
            onChange={setRemainingTo}
            onCreated={(id) => {
              onEdges(
                withCoveredDefault(routeRemaining({ labels, values: unrouted, to: id }), values),
              )
              setRemainingTo("")
            }}
          />
          <Button
            variant="outline"
            size="sm"
            data-testid="branch-remaining-apply"
            disabled={remainingTo === ""}
            onClick={() => {
              onEdges(
                withCoveredDefault(
                  routeRemaining({ labels, values: unrouted, to: remainingTo }),
                  values,
                ),
              )
              setRemainingTo("")
            }}
          >
            Route them
          </Button>
        </div>
      )}
    </>
  )
}

function TypedCases({
  labels,
  onEdges,
  targets,
  kind,
  note,
}: CasesProps & { kind: "text" | "whole number"; note: string | null }) {
  const cases = caseLabels(labels)
  const taken = labels.map((g) => g.label)
  const [value, setValue] = useState("")
  const [to, setTo] = useState("")
  const problem = value.trim() === "" ? null : caseValueProblem({ text: value, kind, taken })

  return (
    <>
      {note && <div className={look.note.warning}>{note}</div>}
      <table className="branch-case-table" data-testid="branch-cases">
        <tbody>
          {cases.map((group) => (
            <tr key={group.label} data-testid={`branch-case-${group.label}`}>
              <td>
                <CaseName
                  key={group.label}
                  label={group.label}
                  kind={kind}
                  taken={taken}
                  onRename={(next) => onEdges(renameCase({ labels, from: group.label, to: next }))}
                />
              </td>
              <td>
                →{" "}
                <TargetSelect
                  label={`${group.label} target`}
                  value={group.targets[0]?.to ?? ""}
                  targets={targets}
                  testId={`branch-case-${group.label}-target`}
                  onChange={(next) => onEdges(routeLabel({ labels, label: group.label, to: next }))}
                />
                <GuardedNote group={group} />
              </td>
              <td>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Remove case ${group.label}`}
                  onClick={() => onEdges(removeLabel(labels, group.label))}
                >
                  <XIcon aria-hidden="true" />
                </Button>
              </td>
            </tr>
          ))}
          <DefaultRow labels={labels} onEdges={onEdges} targets={targets} />
        </tbody>
      </table>
      <div
        className="row add-edge flex flex-wrap items-center gap-x-2 gap-y-1.5"
        data-testid="branch-case-add"
      >
        <Input
          className="font-regular"
          aria-label="new case value"
          placeholder={kind === "whole number" ? "a number" : "a value, e.g. GOLD"}
          value={value}
          aria-invalid={problem !== null}
          data-testid="branch-case-new"
          onChange={(e) => setValue(e.target.value)}
        />
        <TargetSelect
          label="new case target"
          value={to}
          targets={targets}
          testId="branch-case-new-target"
          onChange={setTo}
          onCreated={(id) => {
            if (value.trim() === "" || problem !== null) return setTo(id)

            onEdges(addLabel({ labels, label: value.trim(), to: id }))
            setValue("")
            setTo("")
          }}
        />
        <Button
          variant="outline"
          size="sm"
          data-testid="branch-case-new-add"
          disabled={value.trim() === "" || problem !== null || to === ""}
          onClick={() => {
            onEdges(addLabel({ labels, label: value.trim(), to }))
            setValue("")
            setTo("")
          }}
        >
          + case
        </Button>
      </div>
      {problem && (
        <div className={look.note.danger} data-testid="branch-case-new-problem">
          {problem}
        </div>
      )}
    </>
  )
}

/** A case value, renamed on blur or Enter; an invalid name reverts and says why (one rule with add). */
function CaseName({
  label,
  kind,
  taken,
  onRename,
}: {
  label: string
  kind: "text" | "whole number"
  taken: readonly string[]
  onRename: (next: string) => void
}) {
  const [text, setText] = useState(label)
  const [problem, setProblem] = useState<string | null>(null)
  const commit = () => {
    const next = text.trim()

    if (next === label) {
      setText(label)

      return
    }

    const why = caseValueProblem({ text: next, kind, taken: taken.filter((t) => t !== label) })

    if (why) {
      setProblem(`${why}; kept “${label}”`)
      setText(label)

      return
    }

    setProblem(null)
    onRename(next)
  }

  return (
    <>
      <Input
        className="font-regular"
        aria-label={`case ${label}`}
        value={text}
        data-testid={`branch-case-${label}-value`}
        onChange={(e) => {
          setText(e.target.value)
          setProblem(null)
        }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit()
        }}
      />
      {problem && (
        <div className={look.note.danger} data-testid={`branch-case-${label}-problem`}>
          {problem}
        </div>
      )}
    </>
  )
}
