/**
 * "Which choice does each answer stand for?": under an input that takes a fixed set of system
 * choices and is filled from a question, one row per answer ("Voltage issue → Voltage"), the
 * choice picked from a dropdown. Answers the builder matched by name are already picked; the
 * author confirms or picks the rest. Once every answer has a choice the input holds the
 * generated mapping (`model/values/answer-mapping.ts`); no code or expression is shown.
 */
import { useState } from "react"

import { Button } from "@/shared/ui/button"
import { OptionSelect } from "@/shared/ui/option-select"

import type { Answer } from "../../../model/editors/answers/answers"
import {
  isComplete,
  mappingExpression,
  matchAll,
  unfitAnswers,
  type Choice,
  type Pairs,
} from "../../../model/values/answer-mapping"

interface ChooseInput {
  answer: string
  value: string
}

/** Pairs each answer of a question with one of an input's fixed system choices. */
export function AnswerMapping({
  slot,
  answers,
  choices,
  stored,
  onWrite,
  testId,
}: {
  slot: string
  answers: readonly Answer[]
  choices: readonly Choice[]
  /** The pairs the input already holds (a generated mapping), when it does. */
  stored: Pairs | null
  /** Called with the generated expression once every answer has a choice. */
  onWrite: (expression: string) => void
  testId: string
}) {
  const initial: Pairs = stored ?? matchAll(answers, choices)
  const [picked, setPicked] = useState<Pairs>(initial)
  const valid: Pairs = Object.fromEntries(
    Object.entries(picked).filter(([, value]) => choices.some((c) => c.value === value)),
  )
  const complete = isComplete(answers, valid)
  const stale = stored !== null && unfitAnswers({ answers, pairs: stored, choices }).length > 0
  const choose = ({ answer, value }: ChooseInput) => {
    const next: Record<string, string> = { ...valid }

    if (value === "") delete next[answer]
    else next[answer] = value

    setPicked(next)

    if (isComplete(answers, next)) onWrite(mappingExpression({ slot, answers, pairs: next }))
  }

  return (
    <div className="answer-mapping" data-testid={testId}>
      <div className="text-xs leading-xs text-text-tertiary">
        {stored && !stale
          ? "Each answer is matched to one of the system’s choices:"
          : "The system only accepts its own choices. Say which one each answer stands for:"}
      </div>
      {answers.map((answer, index) => (
        <div
          key={answer.id}
          className="answer-mapping-row flex flex-wrap items-center gap-x-2 gap-y-1.5"
          data-testid={`${testId}-row-${index}`}
        >
          <span>{answer.label}</span>
          <span aria-hidden="true">→</span>
          <OptionSelect
            className="w-full font-regular"
            aria-label={`Choice for ${answer.label}`}
            data-testid={`${testId}-pick-${index}`}
            value={valid[answer.id] ?? ""}
            onValueChange={(next) => choose({ answer: answer.id, value: next })}
            options={[
              { value: "", label: "Pick a choice…" },
              ...choices.map((choice) => ({ value: choice.value, label: choice.label })),
            ]}
          />
        </div>
      ))}
      {complete && stored === null && (
        <Button
          variant="outline"
          size="sm"
          data-testid={`${testId}-confirm`}
          onClick={() => onWrite(mappingExpression({ slot, answers, pairs: valid }))}
        >
          Use these matches
        </Button>
      )}
    </div>
  )
}
