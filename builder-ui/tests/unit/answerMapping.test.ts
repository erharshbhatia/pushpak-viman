import { describe, expect, it } from "vitest"

import type { ScopeEntry } from "@/entities/flow/model/data-scope"
import { humanise } from "@/entities/flow/model/plain-words"
import { autoFillInputs } from "@/pages/draft/model/editors/autofill/auto-inputs"
import {
  answersOfSlot,
  choicesOfType,
  describePairs,
  isComplete,
  mappingExpression,
  matchAll,
  matchChoice,
  readMapping,
  unfitAnswers,
  valueForInput,
} from "@/pages/draft/model/values/answer-mapping"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

const SYSTEM = defined(
  choicesOfType({
    type: "enum[UNREACHABLE, SLOWDOWN]",
    labels: { SLOWDOWN: "Slowdown problem" },
    humanise,
  }),
  "choices of type enum[UNREACHABLE, SLOWDOWN]",
)

const spec = (choices: string[], labels: Record<string, string>): JsonObject => {
  const template = `${choices
    .map((c, i) => `{% ${i === 0 ? "if" : "elif"} item == '${c}' %}${labels[c]}`)
    .join("")}{% else %}{{ item }}{% endif %}`

  return {
    nodes: {
      ask: { type: "CHOOSE", choices, choice_labels: "ask_answers", save_as: "ctx.ask_the_issue" },
    },
    responses: { ask_answers: { text: { en: { default: template } } } },
  }
}

const REPORTED = spec(["unreachable", "slowdown_issue"], {
  unreachable: "Unreachable",
  slowdown_issue: "Slowdown issue",
})

describe("choices of an input type", () => {
  it("reads enum values with their words, else the value in words", () => {
    expect(SYSTEM).toEqual([
      { value: "UNREACHABLE", label: "Unreachable" },
      { value: "SLOWDOWN", label: "Slowdown problem" },
    ])
    expect(choicesOfType({ type: "string", labels: null, humanise })).toBeNull()
    expect(choicesOfType({ type: "list<enum[A, B]>", labels: null, humanise })).toBeNull()
  })
})

describe("matching answers to choices", () => {
  const answers = answersOfSlot(REPORTED, "ask_the_issue")

  it("reads the answers of the question that saves the slot, with their words", () => {
    expect(answers).toEqual([
      { id: "unreachable", label: "Unreachable" },
      { id: "slowdown_issue", label: "Slowdown issue" },
    ])
    expect(answersOfSlot(REPORTED, "other")).toEqual([])
  })

  it("matches by name ignoring case, underscores and spaces, then by label similarity", () => {
    expect(matchChoice(defined(answers[0], "first answer"), SYSTEM)?.value).toBe("UNREACHABLE")
    // "Slowdown issue" shares half its words with "Slowdown": the only close choice.
    expect(matchChoice(defined(answers[1], "second answer"), SYSTEM)?.value).toBe("SLOWDOWN")
    expect(matchAll(answers, SYSTEM)).toEqual({
      unreachable: "UNREACHABLE",
      slowdown_issue: "SLOWDOWN",
    })
    expect(describePairs({ answers, pairs: matchAll(answers, SYSTEM), choices: SYSTEM })).toEqual([
      "Unreachable → Unreachable",
      "Slowdown issue → Slowdown problem",
    ])
  })

  it("leaves an answer unmatched when nothing is close or two choices tie", () => {
    expect(matchChoice({ id: "no_quota", label: "No quota" }, SYSTEM)).toBeNull()
    const tie = defined(
      choicesOfType({ type: "enum[NODE_MEMORY, NODE_DISK]", labels: null, humanise }),
      "choices of type enum[NODE_MEMORY, NODE_DISK]",
    )

    expect(matchChoice({ id: "node", label: "Node" }, tie)).toBeNull()
    expect(isComplete(answers, { unreachable: "UNREACHABLE" })).toBe(false)
  })

  it("finds answers whose pair is not a choice", () => {
    expect(
      unfitAnswers({
        answers,
        pairs: { unreachable: "UNREACHABLE", slowdown_issue: "WRONG" },
        choices: SYSTEM,
      }),
    ).toEqual([answers[1]])
  })
})

describe("the stored mapping", () => {
  const answers = answersOfSlot(REPORTED, "ask_the_issue")
  const pairs = { unreachable: "UNREACHABLE", slowdown_issue: "SLOWDOWN" }

  it("is a chain of equality tests the engine already evaluates, and reads back", () => {
    const expression = mappingExpression({ slot: "ask_the_issue", answers, pairs })

    expect(expression).toBe(
      "ctx.ask_the_issue == 'unreachable' ? 'UNREACHABLE' : ctx.ask_the_issue == 'slowdown_issue' ? 'SLOWDOWN' : ''",
    )
    expect(readMapping(expression)).toEqual({ slot: "ask_the_issue", pairs })
  })

  it("does not read another expression as a mapping", () => {
    expect(readMapping("ctx.a == 'x' ? 'X' : 'Y'")).toBeNull()
    expect(readMapping("ctx.a == 'x' ? 'X' : ctx.b == 'y' ? 'Y' : ''")).toBeNull()
    expect(readMapping("ctx.account.account_id")).toBeNull()
    expect(readMapping(undefined)).toBeNull()
  })
})

describe("filling an input from a question", () => {
  it("writes the mapping when every answer matched, keeps the path when one did not", () => {
    expect(valueForInput({ path: "ctx.ask_the_issue", choices: SYSTEM, spec: REPORTED })).toContain(
      "== 'slowdown_issue' ? 'SLOWDOWN'",
    )
    const odd = spec(["unreachable", "no_quota"], {
      unreachable: "Unreachable",
      no_quota: "No quota",
    })

    expect(valueForInput({ path: "ctx.ask_the_issue", choices: SYSTEM, spec: odd })).toBe(
      "ctx.ask_the_issue",
    )
    // Answers that already are the choices need no mapping; other inputs are untouched.
    const same = spec(["UNREACHABLE", "SLOWDOWN"], {
      UNREACHABLE: "Unreachable",
      SLOWDOWN: "Slowdown",
    })

    expect(valueForInput({ path: "ctx.ask_the_issue", choices: SYSTEM, spec: same })).toBe(
      "ctx.ask_the_issue",
    )
    expect(valueForInput({ path: "ctx.ask_the_issue", choices: null, spec: REPORTED })).toBe(
      "ctx.ask_the_issue",
    )
  })

  it("autofills the lookup input with the mapping (the unreachable instance case)", () => {
    const scope: ScopeEntry[] = [
      { path: "ctx.ask_the_issue", type: "string", origin: "context", availability: "always" },
    ]
    const filled = autoFillInputs({
      inputs: [
        {
          name: "issue",
          type: "enum[UNREACHABLE, SLOWDOWN]",
          required: true,
          enumLabels: { SLOWDOWN: "Slowdown problem" },
        },
      ],
      current: {},
      scope,
      spec: REPORTED,
    })

    expect(readMapping(filled.issue)?.pairs).toEqual({
      unreachable: "UNREACHABLE",
      slowdown_issue: "SLOWDOWN",
    })
  })
})
