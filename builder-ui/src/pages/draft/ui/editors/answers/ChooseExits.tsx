/**
 * Where a CHOOSE goes, one plain row per answer: "If they
 * choose “No power” → [step]" edits the answer's own exit, `choice.<value>`, on the question
 * itself — no extra node. "Any other answer → [step]" is `next`: it is where answers without
 * their own step go, needed only while one has none. The other ways out (extra options, errors)
 * follow as generic rows. Answers from a lookup route by one "then" row (the generic rows).
 */
import {
  CHOICE_PREFIX,
  choiceExit,
  chooseExitLabels,
  readAnswers,
} from "../../../model/editors/answers/answers"
import { typesAnswers } from "../../../model/editors/answers/choose-mode"
import { routeLabel } from "../../../model/editors/edges/branch-model"
import { labelOptions } from "../../../model/editors/edges/labels"
import { useEditorEnv } from "../../../model/editors/env"
import type { ExitsEditorProps } from "../../../model/editors/types"
import { TargetSelect } from "../edges/EdgesEditor"
import { ExitRows } from "../exits/ExitRows"

const NEXT = "next"

function targetOf(labels: ExitsEditorProps["labels"], label: string): string {
  const group = labels.find((g) => g.label === label)

  return group && group.form === "single" ? (group.targets[0]?.to ?? "") : ""
}

/** A CHOOSE's ways out: one per answer and extra button, then the other exits. */
export function ChooseExits(props: ExitsEditorProps) {
  const { nodeId, config, labels, onEdges, targets } = props
  const env = useEditorEnv()
  const allowed = labelOptions({
    type: "CHOOSE",
    config,
    usedLabels: labels.map((g) => g.label),
    nodeTypes: env.catalog.nodeTypes,
    subgraphs: env.catalog.subgraphs,
    definition: { edgeLabels: chooseExitLabels },
  })
  const { answers } = readAnswers({ config, spec: env.spec })

  if (!typesAnswers(config) || answers.length === 0) {
    return (
      <ExitRows
        nodeId={nodeId}
        config={config}
        labels={labels}
        onEdges={onEdges}
        targets={targets}
        allowed={allowed}
      />
    )
  }

  const others = targetOf(labels, NEXT)
  const unrouted = answers.filter((a) => targetOf(labels, choiceExit(a.id)) === "")
  const answerExits = answers.map((a) => choiceExit(a.id))
  // Generic rows: the rest, but not the answers' own exits nor "any other answer".
  const rest = allowed.filter((a) => a.label !== NEXT && !a.label.startsWith(CHOICE_PREFIX))

  return (
    <div className="exit-rows" data-testid="answer-exits">
      {answers.map((answer) => {
        const own = targetOf(labels, choiceExit(answer.id))

        return (
          <div key={answer.id} className="exit-row" data-testid={`answer-exit-${answer.id}`}>
            <span className="exit-words">If they choose “{answer.label}”</span>
            <span className="exit-arrow" aria-hidden>
              →
            </span>
            <TargetSelect
              label={`If they choose ${answer.label}`}
              context={answer.label}
              value={own}
              targets={targets}
              emptyLabel={others ? "— same as any other answer —" : "— not connected yet —"}
              testId={`answer-exit-${answer.id}-target`}
              onChange={(to) => onEdges(routeLabel({ labels, label: choiceExit(answer.id), to }))}
            />
          </div>
        )
      })}
      {(unrouted.length > 0 || others !== "") && (
        <div className="exit-row" data-testid="answer-exit-others">
          <span className="exit-words">
            {unrouted.length === answers.length ? "When they pick an answer" : "Any other answer"}
          </span>
          <span className="exit-arrow" aria-hidden>
            →
          </span>
          <TargetSelect
            label="Any other answer"
            context="any other answer"
            value={others}
            targets={targets}
            emptyLabel={unrouted.length > 0 ? "— not connected yet —" : "— not needed —"}
            testId="edge-next-target-0"
            onChange={(to) => onEdges(routeLabel({ labels, label: NEXT, to }))}
          />
          {unrouted.length === 0 && others !== "" && (
            <span className="text-xs leading-xs text-text-tertiary">
              every answer has its own step, so this is never taken
            </span>
          )}
        </div>
      )}
      <ExitRows
        nodeId={nodeId}
        config={config}
        labels={labels}
        onEdges={onEdges}
        targets={targets}
        allowed={rest}
        hide={[NEXT, ...answerExits]}
      />
    </div>
  )
}
