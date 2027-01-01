/**
 * The edge editor (graph-format §6.2): a node's outgoing edges by label. A plain label
 * picks one target; a guarded list is edited as ordered branches, each `when` in the condition
 * builder ("Edit as expression" for CEL, checked live against the working document
 * with `result` in scope; first match wins; the entry without `when` is the else branch),
 * reorderable. BRANCH has its own routing editor (`BranchRouting.tsx`). Labels offered come
 * from the catalog (required, optional, common) and from the node's own config
 * (`option.<id>`, `hint.<source>`); missing required ones are flagged.
 */
import { ArrowDownIcon, ArrowUpIcon, XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import {
  exitTitle,
  prefixHelp,
  textOf,
  addBranch,
  addElse,
  addLabel,
  branchProblems,
  isElse,
  moveBranch,
  removeBranch,
  removeLabel,
  setTarget,
  setWhen,
  simplify,
  type OutgoingLabel,
  humanise,
  PlainDiagnostic,
} from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { Button } from "@/shared/ui/button"

import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import type { EdgeTargetOption, LabelOption } from "../../../model/editors/types"
import { diagnosticsUnder, formatPath } from "../../../model/graph/session"
import { TargetPicker } from "../inline/TargetPicker"
import { Combo } from "../widgets/simple"
import { ConditionField } from "./ConditionField"

/** Node types whose edge guards may read the node's own output as `result` (graph-format §6.2). */
const RESULT_TYPES = new Set(["ACT", "FETCH", "AGENT", "EXTRACT", "SUBGRAPH"])
const NO_CODES: readonly string[] = []

/** Where `addBranch` puts a new branch: first in a plain edge (which becomes the else), else
 * before the else branch, else last. */
function branchInsertAt(group: OutgoingLabel): number {
  if (group.form === "single") return 0

  const elseAt = group.targets.findIndex(isElse)

  return elseAt < 0 ? group.targets.length : elseAt
}

/** A node's edges, the labels it may add and the steps they can go to. */
export interface EdgesEditorProps {
  nodeId: string
  labels: OutgoingLabel[]
  /** Labels this node may take (catalog + config). */
  allowed: readonly LabelOption[]
  /** Dotted prefixes it may also use (`business_error.`). */
  prefixes: readonly string[]
  /** The business error codes the node's tools declare (catalog `business_errors`). */
  declaredCodes?: readonly string[]
  targets: readonly EdgeTargetOption[]
  onChange: (labels: OutgoingLabel[]) => void
}

/** A node's edges by label, with a row to add one. */
export function EdgesEditor(props: EdgesEditorProps) {
  const { labels, allowed, onChange } = props
  const problems = branchProblems(labels)
  const used = new Set(labels.map((g) => g.label))
  const missing = allowed.filter((a) => a.required && !used.has(a.label))

  return (
    <div className="edges" data-testid="edges-editor">
      {labels.map((group) => (
        <LabelGroup
          key={group.label}
          {...props}
          group={group}
          required={allowed.some((a) => a.required && a.label === group.label)}
          problems={problems.filter((p) => p.label === group.label)}
        />
      ))}
      {missing.length > 0 && (
        <div className={look.note.danger} data-testid="edges-missing">
          missing required edge{missing.length > 1 ? "s" : ""}:{" "}
          {missing.map((m) => m.label).join(", ")}
        </div>
      )}
      <AddEdge
        {...props}
        used={used}
        onAdd={(label, to) => onChange(addLabel({ labels, label, to }))}
      />
    </div>
  )
}

/**
 * The target picker (grouped, described, with "＋ new …" entries that add a step); `emptyLabel`
 * keeps an empty choice that means "no edge" (e.g. "— anything else —").
 */
export const TargetSelect = TargetPicker

/** One edge label's targets: a single step, or a list of conditional ones. */
export function LabelGroup({
  nodeId,
  labels,
  group,
  required,
  targets,
  problems,
  onChange,
}: EdgesEditorProps & {
  group: OutgoingLabel
  required: boolean
  problems: ReturnType<typeof branchProblems>
}) {
  const env = useEditorEnv()
  const rows = useRowKeys(group.targets.length)
  const label = group.label
  const first = group.targets[0]
  const testId = `edge-${label}`
  const add = () => {
    rows.inserted(branchInsertAt(group))
    onChange(addBranch({ labels, label, to: first?.to ?? "" }))
  }

  return (
    <fieldset className="edge-group" data-testid={testId}>
      <legend>
        <code title={exitTitle({ label, type: env.nodeType })}>{label}</code>{" "}
        <HelpLink
          to={helpRef.edgeLabel({ type: env.nodeType, label })}
          label={`edge ${label}`}
          testId={`help-${testId}`}
        />
        {required && (
          <span className="required" title="required">
            {" "}
            *
          </span>
        )}
        {!required && (
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={`Remove edge ${label}`}
            onClick={() => onChange(removeLabel(labels, label))}
          >
            <XIcon aria-hidden="true" />
          </Button>
        )}
      </legend>
      {group.form === "single" && first ? (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <TargetSelect
            label={`${label} target`}
            context={humanise(label)}
            value={first.to}
            targets={targets}
            testId={`${testId}-target-0`}
            onChange={(to) => onChange(setTarget({ labels, label, index: 0, to }))}
          />
          <Button variant="outline" size="sm" onClick={add}>
            + condition
          </Button>
        </div>
      ) : (
        <>
          <div className="branches-help text-text-tertiary">
            first true guard wins; else last{" "}
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.edges, anchor: "guarded" })}
              label="guarded branches"
              testId={`help-${testId}-guarded`}
            />
          </div>
          <ol className="branches">
            {group.targets.map((target, index) => {
              const path = `edges.${label}[${index}].when`
              const found = diagnosticsUnder(env.diagnostics, path)

              return (
                <li
                  key={rows.keys[index]}
                  className="branch"
                  data-testid={`${testId}-branch-${index}`}
                >
                  {isElse(target) ? (
                    <span className="else-badge">else</span>
                  ) : (
                    <ConditionField
                      id={`edge-${nodeId}-${label}-${index}`}
                      value={textOf(target.when)}
                      onChange={(text) => onChange(setWhen({ labels, label, index, when: text }))}
                      yamlPath={`nodes.${nodeId}.${formatPath(["edges", label, index, "when"])}`}
                      locals={RESULT_TYPES.has(env.nodeType) ? ["result"] : []}
                      testId={`${testId}-when-${index}`}
                    />
                  )}
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
                    <span className="text-text-tertiary">→</span>
                    <TargetSelect
                      label={`${label} branch ${index + 1} target`}
                      context={`${humanise(label)} ${index + 1}`}
                      value={target.to}
                      targets={targets}
                      testId={`${testId}-target-${index}`}
                      onChange={(to) => onChange(setTarget({ labels, label, index, to }))}
                    />
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Move ${label} branch ${index + 1} up`}
                      disabled={index === 0}
                      onClick={() => {
                        rows.moved(index, -1)
                        onChange(moveBranch({ labels, label, index, delta: -1 }))
                      }}
                    >
                      <ArrowUpIcon aria-hidden="true" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Move ${label} branch ${index + 1} down`}
                      disabled={index === group.targets.length - 1}
                      onClick={() => {
                        rows.moved(index, 1)
                        onChange(moveBranch({ labels, label, index, delta: 1 }))
                      }}
                    >
                      <ArrowDownIcon aria-hidden="true" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Remove ${label} branch ${index + 1}`}
                      onClick={() => {
                        rows.removed(index)
                        onChange(removeBranch({ labels, label, index }))
                      }}
                    >
                      <XIcon aria-hidden="true" />
                    </Button>
                  </div>
                  {problems.flatMap((p) =>
                    p.index === index
                      ? [
                          <div key={p.message} className={look.note.warning}>
                            {p.message}
                          </div>,
                        ]
                      : [],
                  )}
                  {found.map((d) => (
                    <div
                      key={`${d.code}:${d.yaml_path}:${d.message}`}
                      className={`check ${d.severity === "error" ? "error" : "warn"}`}
                    >
                      <PlainDiagnostic d={d} />
                    </div>
                  ))}
                </li>
              )
            })}
          </ol>
        </>
      )}
      {group.form === "list" && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <Button variant="outline" size="sm" data-testid={`${testId}-add-branch`} onClick={add}>
            + branch
          </Button>
          {!group.targets.some(isElse) && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                rows.inserted(group.targets.length)
                onChange(addElse({ labels, label, to: group.targets.at(-1)?.to ?? "" }))
              }}
            >
              + else
            </Button>
          )}
          {group.targets.length === 1 && first && isElse(first) && (
            <Button variant="outline" size="sm" onClick={() => onChange(simplify(labels, label))}>
              make plain edge
            </Button>
          )}
        </div>
      )}
      {problems.flatMap((p) =>
        p.index === null
          ? [
              <div key={p.message} className={look.note.warning}>
                {p.message}
              </div>,
            ]
          : [],
      )}
    </fieldset>
  )
}

/** The mark before an exit's title in the add list: required, common, or none. */
function exitMark(option: LabelOption): string {
  if (option.required) return "required · "

  return option.common ? "common · " : ""
}

function AddEdge({
  allowed,
  declaredCodes = NO_CODES,
  prefixes,
  targets,
  used,
  onAdd,
  addLabelText = "+ edge",
}: EdgesEditorProps & {
  used: ReadonlySet<string>
  onAdd: (label: string, to: string) => void
  addLabelText?: string
}) {
  const env = useEditorEnv()
  const [label, setLabel] = useState("")
  const [to, setTo] = useState("")
  // Each label with what it means (`exitTitle`), marked required or common.
  const options = [
    ...allowed.flatMap((a) =>
      used.has(a.label)
        ? []
        : [
            {
              value: a.label,
              label: `${exitMark(a)}${exitTitle({ label: a.label, type: env.nodeType })}`,
            },
          ],
    ),
    ...prefixes.map((p) => ({
      value: p,
      label: `add a qualifier · ${exitTitle({ label: p, type: env.nodeType })}`,
    })),
  ]
  // A dotted prefix being completed (`business_error.…`): say how to finish it.
  const prefix = prefixes.find((p) => label.startsWith(p))
  const valid = /^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$/.test(label) && !used.has(label)

  return (
    <div className="add-edge flex flex-wrap items-center gap-x-2 gap-y-1.5">
      <Combo
        id="add-edge-label"
        value={label}
        options={options}
        placeholder="edge label"
        testId="add-edge-label"
        onChange={setLabel}
      />
      <TargetSelect
        label="new edge target"
        value={to}
        targets={targets}
        testId="add-edge-target"
        onChange={setTo}
        onCreated={(id) => {
          if (!valid) return setTo(id)

          onAdd(label, id)
          setLabel("")
          setTo("")
        }}
      />
      <Button
        variant="outline"
        size="sm"
        disabled={!valid || !to}
        onClick={() => {
          onAdd(label, to)
          setLabel("")
          setTo("")
        }}
      >
        {addLabelText}
      </Button>
      {prefix && (
        <div
          className="add-edge-prefix-help text-xs leading-xs text-text-tertiary"
          data-testid="add-edge-prefix-help"
        >
          {prefixHelp(prefix, declaredCodes)}
        </div>
      )}
    </div>
  )
}
