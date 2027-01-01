/**
 * The "Bot should be" form (graph-format §12 `expect`): status, cursor, says, never says, saved
 * values, last edge, binding and other root, each picked from the scenario world when it knows.
 */
import { CaretRightIcon } from "@phosphor-icons/react"

import { nodeName } from "@/entities/flow"
import { foldSummary } from "@/features/check-run"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { BINDING_ACTS, optionalText, put, textValue } from "../../model/tests/forms"
import { enumValues, slotTypeOf } from "../../model/tests/positions"
import { STATUS_CHOICES } from "../../model/tests/words"
import { useWorld } from "../../model/tests/world"
import {
  FormField as Field,
  Group,
  LinesInput,
  MapRows,
  PickSelect,
  SuggestInput,
  TypedValueInput,
} from "./pickers"

/** The "Bot should be" checks as a form. */
export function ExpectForm({
  value,
  onChange,
}: {
  value: JsonObject
  onChange: (next: JsonObject) => void
}) {
  const world = useWorld()
  const set = (key: string, v: JsonValue | undefined) =>
    onChange(put({ object: value, key, value: v }))
  const cursor = textValue(value.cursor)
  const unknownCursor =
    cursor !== "" && world.paths.length > 0 && !world.loading && !knownPath(cursor, world.paths)
  const binding = asObject(value.binding)
  const more =
    value.last_edge !== undefined || value.binding !== undefined || value.root !== undefined

  return (
    <div className="flex flex-col gap-3.5">
      <div className="grid grid-cols-2 gap-3.5">
        <Field label="Status">
          <PickSelect
            ariaLabel="expect status"
            empty="— any —"
            value={textValue(value.status)}
            options={STATUS_CHOICES}
            onChange={(v) => set("status", optionalText(v))}
          />
        </Field>
        <Field
          label="At the card"
          help="Where the conversation stopped: a question, a wait or a hand-over (any when empty)."
        >
          {world.pathChoices.length > 0 ? (
            <PickSelect
              ariaLabel="expect cursor"
              empty="— any —"
              value={cursor}
              options={
                world.waitChoices.length > 0 &&
                (cursor === "" || world.waitChoices.some((c) => c.value === cursor))
                  ? world.waitChoices
                  : world.pathChoices
              }
              unknownLabel="not a step of this workflow"
              onChange={(v) => set("cursor", optionalText(v))}
            />
          ) : (
            <SuggestInput
              ariaLabel="expect cursor"
              value={cursor}
              options={world.paths}
              invalid={unknownCursor}
              onChange={(v) => set("cursor", optionalText(v))}
            />
          )}
        </Field>
        <Field
          label="Says"
          help="Each phrase must appear in a reply since the last input. One per line."
        >
          <LinesInput
            ariaLabel="expect says"
            value={value.says}
            onChange={(v) => set("says", v.length ? v : undefined)}
          />
        </Field>
        <Field
          label="Never says"
          help="No reply since the last input contains any of these. One per line."
        >
          <LinesInput
            ariaLabel="expect never says"
            value={value.never_says}
            onChange={(v) => set("never_says", v.length ? v : undefined)}
          />
        </Field>
      </div>
      {unknownCursor && (
        <span className="text-xs leading-xs text-danger-text" data-testid="unknown-cursor">
          ‘{nodeName(cursor)}’ is not a step of this workflow or of the subgraphs it uses.
        </span>
      )}
      <Group
        label="Saved values"
        help="Something the workflow remembers (for example account.account_id) and the value it must have now."
      >
        <MapRows
          testId="expect-saved-values"
          value={value.ctx}
          keyLabel="saved value"
          keyOptions={[...world.slots.keys()].toSorted()}
          emptyValue=""
          addLabel="+ saved value"
          onChange={(v) => set("ctx", v)}
          renderValue={({ value: v, set: setValue, key: path }) => {
            const type = slotTypeOf(path, world.slots)

            return (
              <TypedValueInput
                label={path || "saved value"}
                value={v}
                type={type}
                suggestions={enumValues(type)}
                onChange={setValue}
              />
            )
          }}
        />
      </Group>
      <details className="group" open={more}>
        <summary className={foldSummary}>
          <CaretRightIcon aria-hidden="true" />
          More checks: the way out it took, how the message was understood, another workflow
        </summary>
        <div className="mt-3.5 grid grid-cols-2 gap-3.5">
          <Field
            label="Last edge"
            help="The edge by which the traversal last left a pause (turn, timeout, …)."
          >
            <SuggestInput
              ariaLabel="expect last edge"
              value={textValue(value.last_edge)}
              options={world.edges}
              onChange={(v) => set("last_edge", optionalText(v))}
            />
          </Field>
          <Field
            label="Turn bound as"
            help="The dialogue act the last customer turn was dispatched with."
          >
            <PickSelect
              ariaLabel="expect binding act"
              empty="— not checked —"
              value={textValue(binding.act)}
              options={BINDING_ACTS}
              onChange={(v) =>
                set("binding", v ? put({ object: binding, key: "act", value: v }) : undefined)
              }
            />
          </Field>
          <Field label="… to root graph" help="Omit to check the act only.">
            <SuggestInput
              ariaLabel="expect binding target"
              value={textValue(binding.target)}
              options={world.roots}
              disabled={!textValue(binding.act)}
              placeholder={textValue(binding.act) ? undefined : "pick the act first"}
              onChange={(v) =>
                set("binding", put({ object: binding, key: "target", value: optionalText(v) }))
              }
            />
          </Field>
          <Field
            label="Read another root graph"
            help="Cursor, status, last edge and saved values read its latest traversal."
          >
            <SuggestInput
              ariaLabel="expect root"
              value={textValue(value.root)}
              options={world.roots}
              onChange={(v) => set("root", optionalText(v))}
            />
          </Field>
        </div>
      </details>
    </div>
  )
}

function knownPath(cursor: string, paths: readonly string[]): boolean {
  return paths.includes(cursor) || paths.some((p) => p.endsWith(`/${cursor}`))
}
