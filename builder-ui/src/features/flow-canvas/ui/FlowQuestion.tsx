/**
 * The question open on the canvas, drawn at the point it was asked from: which way out,
 * the step menu, where a copied branch hangs, replace or add a condition, what happens next, or a
 * short note. The edit layer (`model/use-flow-edits.ts`) holds the question and acts on answers.
 */
import { offersConversationEnd, exitTarget } from "@/entities/flow"

import { exitChoices, typeGroups } from "../model/exit-choices"
import type { FlowQuestionProps } from "../model/use-flow-edits"
import { ConnectChoice, ExitPicker, FlowNote, NextStepPicker, StepMenu } from "./FlowDialogs"

/** One dialog per kind of question. */
export function FlowQuestion({ ask, actions }: FlowQuestionProps) {
  const { spec, catalog, nameOf, setAsk } = actions
  const cancel = () => setAsk(null)

  if (ask.kind === "exit")
    return (
      <ExitPicker
        at={ask.at}
        stepName={nameOf(ask.source)}
        choices={exitChoices({ spec, stepId: ask.source, catalog })}
        more={exitChoices({ spec, stepId: ask.source, catalog, all: true })}
        nameOf={nameOf}
        onPick={(label) =>
          actions.chooseExit({
            source: ask.source,
            label,
            onto: ask.onto,
            flow: ask.flow,
            at: ask.at,
          })
        }
        onCancel={cancel}
      />
    )

  if (ask.kind === "note") return <FlowNote at={ask.at} text={ask.text} onClose={cancel} />

  if (ask.kind === "menu")
    return (
      <StepMenu
        at={ask.at}
        stepName={nameOf(ask.step)}
        onDuplicateBranch={() => actions.startBranch(ask.step, ask.at)}
        onCancel={cancel}
      />
    )

  if (ask.kind === "branch") {
    const free = actions.freeExits(ask.step)?.free ?? []

    return (
      <ExitPicker
        at={ask.at}
        stepName={nameOf(ask.source)}
        choices={free}
        more={free}
        nameOf={nameOf}
        onPick={(label) => {
          setAsk(null)
          actions.copyBranch(ask.step, { source: ask.source, label })
        }}
        onCancel={cancel}
      />
    )
  }

  if (ask.kind === "double") {
    const current = exitTarget({ spec, source: ask.source, label: ask.label }) ?? ""

    return (
      <ConnectChoice
        at={ask.at}
        source={nameOf(ask.source)}
        current={nameOf(current)}
        target={ask.onto ? nameOf(ask.onto) : "a new step"}
        onReplace={() => actions.answerDouble(ask, "replace")}
        onCondition={() => actions.answerDouble(ask, "condition")}
        onCancel={cancel}
      />
    )
  }

  const end = () => {
    setAsk(null)
    actions.endConversation({ flow: ask.flow, from: ask.from, choice: ask.choice })
  }

  return (
    <NextStepPicker
      at={ask.at}
      groups={typeGroups(catalog)}
      onPick={(type) => {
        setAsk(null)
        actions.createAt({ type, flow: ask.flow, from: ask.from, choice: ask.choice })
      }}
      onEnd={offersConversationEnd(spec) ? end : undefined}
      onCancel={cancel}
    />
  )
}
