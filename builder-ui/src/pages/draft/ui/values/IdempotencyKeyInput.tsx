/**
 * An ACT's duplicate prevention: automatic, so there is nothing to
 * pick. The panel says what it does in one sentence, and "How is this kept unique?" opens the
 * inputs it uses and, for an author who needs it, "Use my own rule" (a formula). A key the
 * author wrote stays theirs, with "Go back to automatic".
 */
import { useState } from "react"

import { cleared, textOf, humanise } from "@/entities/flow"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { useEditorEnv } from "../../model/editors/env"
import {
  defaultKey,
  isAutomaticKey,
  keyInputNames,
  keyInputsOf,
  keyName,
  type KeyInput,
} from "../../model/values/idempotency"
import { CelInput } from "../editors/widgets/CelInput"
import { FormulaReveal } from "./FormulaReveal"

/** The one-line summary: the author's own rule, or what the automatic key tells apart. */
function summaryText(automatic: boolean, words: string): string {
  if (!automatic) return "Your own rule decides when a repeated request counts as the same one."

  return words
    ? `Automatic: the same request is never sent twice for the same ${words}.`
    : "Automatic: the same request is never sent twice in one conversation."
}

/** An ACT's duplicate prevention: the automatic key in words, or the author's own rule. */
export function IdempotencyKeyInput({
  id,
  value,
  onChange,
  yamlPath,
  testId,
  scope,
}: {
  id: string
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
  yamlPath: string
  testId: string
  /** The ACT's config (its tool and inputs). */
  scope: JsonObject
}) {
  const env = useEditorEnv()
  const source = textOf(value)
  const tool = env.catalog.tools.find((t) => t.name === scope.tool)
  const inputs: KeyInput[] = tool ? keyInputsOf(tool) : []
  const values = asObject(scope.input)
  const automatic = tool ? isAutomaticKey({ source, inputs, values }) : source === ""
  const [own, setOwn] = useState(!automatic)
  const names = keyInputNames(inputs, values)
  const words = names.map((n) => humanise(n)).join(" + ")

  // Until an action is picked there is nothing to keep unique.
  if (!tool && automatic) {
    return (
      <div className="idempotency-input">
        <div className="text-xs leading-xs text-text-tertiary" data-testid={`${testId}-summary`}>
          Automatic once you pick what to do.
        </div>
      </div>
    )
  }

  return (
    <div className="idempotency-input">
      <div className="text-xs leading-xs text-text-tertiary" data-testid={`${testId}-summary`}>
        {summaryText(automatic, words)}
      </div>
      <details data-testid={`${testId}-how`} open={!automatic}>
        <summary>How is this kept unique?</summary>
        {automatic ? (
          <p className="text-xs leading-xs">
            Each request is identified by {words || "the conversation"}
            {names.length > 0 ? " as this step gives them" : ""}, within this run of the flow. If
            the customer repeats themselves, the system recognises the request and does not create a
            second one.
          </p>
        ) : null}
        {own || !automatic ? (
          <>
            {/* The formula shows only for an author writing their own rule. */}
            <FormulaReveal
              storeKey={`${env.graphId}:${yamlPath}`}
              summary="Your own rule"
              testId={testId}
            >
              <div className="text-xs leading-xs text-text-tertiary">
                Key: <code data-testid={`${testId}-source`}>{source || "—"}</code>
              </div>
              <CelInput
                id={id}
                value={source}
                onChange={(text) => onChange(text.trim() === "" ? cleared(value) : text)}
                yamlPath={yamlPath}
                placeholder="e.g. ctx.account.id + ':' + traversal.id"
                testId={testId}
              />
            </FormulaReveal>
            {tool && (
              <Button
                variant="link"
                size="sm"
                data-testid={`${testId}-automatic`}
                onClick={() => {
                  setOwn(false)
                  onChange(defaultKey({ name: keyName(scope, env.nodeId), inputs, values }))
                }}
              >
                Go back to automatic
              </Button>
            )}
          </>
        ) : (
          <Button
            variant="link"
            size="sm"
            data-testid={`${testId}-own`}
            onClick={() => setOwn(true)}
          >
            Use my own rule
          </Button>
        )}
      </details>
    </div>
  )
}
