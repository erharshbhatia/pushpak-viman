/**
 * SET as "Remember [name] = [value]": the name is typed in words
 * (a new one creates the value, declared silently and typed from what it is given; an existing
 * one is suggested), and the value is given the plain way. No trip to Settings → Context, and a
 * new row does not start on some unrelated value.
 */
import { XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import {
  typeHint,
  typeKind,
  ctxSlots,
  yamlPathOf,
  type JsonPath,
  humanise,
  uniqueId,
  specContext,
} from "@/entities/flow"
import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { asObject, type JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { rememberedKey, withRememberedSlots } from "../../../model/editors/autofill/save-slot"
import { useEditorEnv } from "../../../model/editors/env"
import { formatPath } from "../../../model/graph/session"
import { ValueInput } from "../../values/ValueInput"

/** What kind of value a slot holds, in words (never the type syntax). */
function kindWords(type: string): string {
  const kind = typeKind(type)

  if (kind === "object") return "a record"

  if (kind === "list") return "a list"

  return typeHint(type)
}

function shownName(key: string): string {
  return key.replace(/^ctx\./, "")
}

function NameInput({
  value,
  onCommit,
  testId,
  listId,
}: {
  value: string
  onCommit: (name: string) => void
  testId: string
  listId: string
}) {
  const [text, setText] = useState<string | null>(null)
  const commit = () => {
    if (text !== null && text.trim() !== "") onCommit(text)

    setText(null)
  }

  return (
    <Input
      className="font-regular"
      aria-label="name of the value to remember"
      list={listId}
      value={text ?? humanise(shownName(value))}
      data-testid={testId}
      spellCheck={false}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit()
      }}
    />
  )
}

interface RenameInput {
  from: string
  name: string
}

/** The values a step remembers from its result, one row per name. */
export function RememberRows({
  value,
  onChange,
  path,
}: {
  value: JsonObject
  onChange: (value: JsonObject) => void
  path: JsonPath
}) {
  const env = useEditorEnv()
  const testId = `field-${formatPath(path)}`
  const listId = `${testId}-names`
  const slots = ctxSlots(env.spec)
  const context = specContext(env.spec)
  const entries = Object.entries(value)
  const rows = useRowKeys(entries.length)

  /** The new map, with any new name declared in the document. */
  const write = (next: JsonObject) => {
    const inline = env.inline

    if (
      inline &&
      withRememberedSlots({
        nodeId: env.nodeId,
        set: next,
        spec: env.spec,
        catalog: env.catalog,
      }) !== env.spec
    ) {
      inline.editSpec((spec) =>
        withRememberedSlots({ nodeId: env.nodeId, set: next, spec, catalog: env.catalog }),
      )
    }

    onChange(next)
  }
  const rename = ({ from, name }: RenameInput) => {
    const to = rememberedKey(name)

    if (to === from || to in value) return

    write(Object.fromEntries(Object.entries(value).map(([k, v]) => [k === from ? to : k, v])))
  }

  return (
    <div className="remember-rows" data-testid={testId}>
      {entries.map(([key, entry], index) => {
        const slot = /^ctx\.([a-z_][a-zA-Z0-9_]*)/.exec(key)?.[1] ?? ""
        const declared = asObject(context[slot])
        const type = typeof declared.type === "string" ? declared.type : null

        return (
          <div key={rows.keys[index]} className="remember-row value-map-row" data-index={index}>
            <span className="text-text-tertiary">Remember</span>
            <NameInput
              value={key}
              listId={listId}
              testId={`${testId}-key-${index}`}
              onCommit={(n) => rename({ from: key, name: n })}
            />
            {slots.length > 0 && (
              <OptionSelect
                className="w-full font-regular"
                aria-label="or pick an existing value"
                value=""
                data-testid={`${testId}-existing-${index}`}
                onValueChange={(next) => {
                  if (next) rename({ from: key, name: next })
                }}
                options={[
                  { value: "", label: "existing…" },
                  ...slots.map((s) => ({
                    value: humanise(shownName(s)),
                    label: humanise(shownName(s)),
                  })),
                ]}
              />
            )}
            <span className="text-text-tertiary">as</span>
            <ValueInput
              id={`${testId}-${index}`}
              value={entry}
              onChange={(next) => write({ ...value, [key]: next ?? "" })}
              yamlPath={yamlPathOf(env.nodeId, [...path, key])}
              expectedType={key === `ctx.${slot}` ? type : null}
              startMode="text"
              testId={`${testId}-value-${index}`}
              ariaLabel={humanise(shownName(key))}
            />
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove ${humanise(shownName(key))}`}
              onClick={() => {
                const { [key]: _removed, ...rest } = value

                rows.removed(index)
                onChange(rest)
              }}
            >
              <XIcon aria-hidden="true" />
            </Button>
            <div
              className="key-hint text-xs leading-xs text-text-tertiary"
              data-testid={`${testId}-hint-${index}`}
            >
              {Object.keys(declared).length > 0
                ? `${humanise(slot)}${type ? ` · ${kindWords(type)}` : ""}`
                : `a new value, “${humanise(slot)}”, kept for later steps`}
            </div>
          </div>
        )
      })}
      <datalist id={listId}>
        {slots.map((s) => (
          <option key={s} value={humanise(shownName(s))}>
            {humanise(shownName(s))}
          </option>
        ))}
      </datalist>
      <Button
        variant="outline"
        size="sm"
        data-testid={`${testId}-add`}
        onClick={() => {
          // Declared once it is named or given a value (an unnamed row leaves nothing behind).
          const taken = [...Object.keys(context), ...Object.keys(value).map(shownName)]

          rows.added()
          onChange({ ...value, [`ctx.${uniqueId("new_value", taken)}`]: "" })
        }}
      >
        + Remember a value
      </Button>
    </div>
  )
}
