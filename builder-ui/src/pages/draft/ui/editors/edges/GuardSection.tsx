/**
 * Node guard and skip (graph-format §6.1, §6.2): `guard` is a condition checked before the node
 * runs; when it is false the traversal follows the node's `skip` edge, which is required
 * whenever a guard is set. The guard is part of the node's config; the skip edge is an edge.
 * The guard is edited in the condition builder (empty means always run), with "Edit as
 * expression" for CEL the builder can't show. It reads as one
 * sentence, "Only run this step if … otherwise go to [step]", under the panel's More options.
 */
import {
  celValue,
  textOf,
  setAt,
  removeLabel,
  type OutgoingLabel,
  PlainDiagnostic,
} from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { routeLabel } from "../../../model/editors/edges/branch-model"
import { SKIP_LABEL } from "../../../model/editors/edges/labels"
import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import type { EdgeTargetOption } from "../../../model/editors/types"
import { diagnosticsUnder } from "../../../model/graph/session"
import { TargetPicker } from "../inline/TargetPicker"
import { ConditionField } from "./ConditionField"

/** The node, its config and edges, and the steps a skip can go to. */
export interface GuardSectionProps {
  nodeId: string
  config: JsonObject
  labels: OutgoingLabel[]
  targets: readonly EdgeTargetOption[]
  onConfig: (config: JsonObject) => void
  onEdges: (labels: OutgoingLabel[]) => void
}

/** The run-only-if condition of a node and where it goes when skipped. */
export function GuardSection({
  nodeId,
  config,
  labels,
  targets,
  onConfig,
  onEdges,
}: GuardSectionProps) {
  const env = useEditorEnv()
  const guard = textOf(config.guard)
  const hasGuard = guard.trim() !== ""
  const hasSkip = labels.some((g) => g.label === SKIP_LABEL)
  const skipTarget = labels.find((g) => g.label === SKIP_LABEL)?.targets[0]?.to ?? ""
  const found = diagnosticsUnder(env.diagnostics, "guard")

  return (
    <fieldset
      className="field m-0 flex min-w-0 flex-col gap-1.5 border-0 p-0"
      aria-labelledby={`guard-label-${nodeId}`}
      data-testid="guard-section"
    >
      <div className="field-head flex items-center gap-1.5">
        <span className={cn("field-label", look.label)} id={`guard-label-${nodeId}`}>
          Only run this step if…
        </span>
        <HelpLink
          to={helpRef.topic({ topic: TOPICS.edges, anchor: "guard-skip" })}
          label="guard and skip"
          testId="help-guard"
        />
      </div>
      <ConditionField
        id={`guard-${nodeId}`}
        value={guard}
        onChange={(text) =>
          onConfig(setAt({ root: config, path: ["guard"], value: celValue(text, config.guard) }))
        }
        yamlPath={`nodes.${nodeId}.guard`}
        optional
        emptyText="Always runs."
        lead="runs only if"
        testId="field-guard"
      />
      {hasGuard && (
        <div
          className={cn(
            "flex flex-wrap items-center gap-2 text-sm text-text-secondary",
            !hasSkip && "rounded-md border border-danger-border bg-danger-bg p-2 text-danger-text",
          )}
          data-testid={hasSkip ? "skip-target" : "skip-missing"}
        >
          <span className="shrink-0">otherwise go to</span>
          <TargetPicker
            label="otherwise go to"
            value={skipTarget}
            targets={targets}
            testId="skip-target-select"
            onChange={(to) => onEdges(routeLabel({ labels, label: SKIP_LABEL, to }))}
          />
          {!hasSkip && (
            <span className="basis-full text-xs leading-xs">
              pick where to go when it doesn’t run
            </span>
          )}
        </div>
      )}
      {!hasGuard && hasSkip && (
        <div className={cn(look.note.warning, "flex flex-wrap items-center gap-2")}>
          Without a condition this step always runs, so its “otherwise” is never used.
          <Button variant="link" size="sm" onClick={() => onEdges(removeLabel(labels, SKIP_LABEL))}>
            remove it
          </Button>
        </div>
      )}
      {found.map((d) => (
        <div
          key={`${d.code}:${d.yaml_path}:${d.message}`}
          className={d.severity === "error" ? look.note.danger : look.note.warning}
        >
          <PlainDiagnostic d={d} />
        </div>
      ))}
    </fieldset>
  )
}
