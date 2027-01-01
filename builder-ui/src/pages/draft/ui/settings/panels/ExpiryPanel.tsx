/**
 * "When a question gets no answer" (V017), in Settings → Where and when:
 * a plain choice between saying goodbye and closing the chat (the closing cards the builder adds
 * by itself) and any card of the workflow, by name (`defaults.on_prompt_expired`).
 */

import { setField, withKey, hasNode, specDefaults, specNodes, nodeIds } from "@/entities/flow"
import { addExpiryEnding, EXPIRY_REPLY_TITLE } from "@/pages/draft/model/graph/expiry-ending"
import type { JsonObject } from "@/shared/lib/json"
import { OptionSelect } from "@/shared/ui/option-select"

import type { PanelProps } from "./props"

const AUTO = "__auto__"

interface ShownChoiceInput {
  target: string
  dangling: boolean
  auto: string | null
}

/** What the picker shows: nothing for an unset or removed card, the closing cards, or the card. */
function shownChoice({ target, dangling, auto }: ShownChoiceInput): string {
  if (target === "" || dangling) return ""

  return target === auto ? AUTO : target
}

/** The closing reply the builder added, when the workflow still has it. */
function autoReply(spec: JsonObject): string | null {
  return (
    specNodes(spec).find(({ type, title }) => type === "RESPOND" && title === EXPIRY_REPLY_TITLE)
      ?.id ?? null
  )
}

/** "When a question gets no answer": the closing cards or any card, by name. */
export function ExpiryPanel({ spec, onChange, scope }: PanelProps) {
  const defaults = specDefaults(spec)
  const target = typeof defaults.on_prompt_expired === "string" ? defaults.on_prompt_expired : ""
  const auto = autoReply(spec)
  const dangling = target !== "" && !hasNode(spec, target)
  const value = shownChoice({ target, dangling, auto })

  const choose = (next: string) => {
    if (next === AUTO) {
      if (auto)
        onChange(
          withKey({
            document: spec,
            key: "defaults",
            value: setField({ object: defaults, key: "on_prompt_expired", value: auto }),
          }),
        )
      else
        onChange(
          addExpiryEnding(
            withKey({
              document: spec,
              key: "defaults",
              value: setField({ object: defaults, key: "on_prompt_expired", value: null }),
            }),
          ),
        )

      return
    }

    onChange(
      withKey({
        document: spec,
        key: "defaults",
        value: setField({
          object: defaults,
          key: "on_prompt_expired",
          value: next === "" ? null : next,
        }),
      }),
    )
  }

  if (nodeIds(spec).length === 0) {
    return (
      <div className="settings-row" data-testid="expiry-choice">
        <span>When a question gets no answer in time, the chat is closed politely.</span>
        <span className="text-text-tertiary">
          (set up by itself once the workflow has its first step)
        </span>
      </div>
    )
  }

  return (
    <fieldset
      className="settings-row m-0 min-w-0 border-0 p-0"
      aria-label="when a question gets no answer"
      data-testid="expiry-choice"
    >
      <span>When a question gets no answer in time:</span>
      <OptionSelect
        className="w-full font-regular"
        aria-label="when a question gets no answer"
        value={value}
        data-testid="expiry-choice-select"
        options={[
          ...(value === "" ? [{ value: "", label: "— choose —" }] : []),
          { value: AUTO, label: "Say goodbye and close the chat" },
          {
            group: "Or go to a card",
            options: scope.nodeIds.flatMap((id) =>
              id === auto ? [] : [{ value: id, label: scope.nodeNames[id] ?? id }],
            ),
          },
        ]}
        onValueChange={choose}
      />
      {dangling && (
        <span className="text-xs leading-xs text-warning-text" data-testid="expiry-choice-missing">
          The card it went to was removed: choose what happens now.
        </span>
      )}
    </fieldset>
  )
}
