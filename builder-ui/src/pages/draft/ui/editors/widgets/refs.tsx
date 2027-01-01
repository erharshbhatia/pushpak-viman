/**
 * Widgets that point at something in the working document: a ctx path, a response, prompt or
 * policy by id (a response shown as the message itself), and a type.
 */

import { useMemo } from "react"

import { ctxSlots, documentRefs, responseTemplate, textOf, textValue } from "@/entities/flow"

import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import type { FieldOf, WidgetProps } from "../../../model/editors/types"
import { REF_SECTION, refOptions } from "../../../model/editors/widgets/ref-options"
import { TypeBuilder } from "../../types/TypeBuilder"
import { useLiveCheck } from "../env"
import { CreateSlot } from "../inline/CreateSlot"
import { InlineMessage } from "../inline/InlineMessage"
import { MessageField } from "../inline/MessageField"
import { CheckLine } from "./CelInput"
import { Combo, testIdOf } from "./simple"

/** A `ctx.<slot>` path (save targets): suggestions are the declared context slots. */
export function CtxPathWidget({
  field,
  value,
  onChange,
  path,
  inputId,
  scope,
}: WidgetProps<FieldOf<"ctxPath">>) {
  const env = useEditorEnv()
  const slots = ctxSlots(env.spec)
  const text = textOf(value)
  const options = [...(field.allowWholeContext ? ["ctx"] : []), ...slots].map((s) => ({ value: s }))
  const valid =
    text === "" ||
    (field.allowWholeContext && text === "ctx") ||
    /^ctx(\.[a-z_][a-zA-Z0-9_]*)+$/.test(text)
  const declared =
    text === "" || text === "ctx" || slots.includes(`ctx.${text.split(".")[1] ?? ""}`)

  return (
    <div>
      <Combo
        id={inputId}
        value={text}
        options={options}
        placeholder="ctx.slot"
        testId={testIdOf(path)}
        onChange={(t) => onChange(textValue(t, value))}
      />
      {!valid && (
        <div className={look.note.danger}>a ctx path looks like ctx.slot or ctx.slot.field</div>
      )}
      {valid && !declared && (
        <div className={look.note.warning}>
          slot {text.split(".")[1]} is not declared in context (Settings)
        </div>
      )}
      {valid && !declared && <CreateSlot target={text} scope={scope} testId={testIdOf(path)} />}
    </div>
  )
}

/**
 * A response of this graph is the message itself ("What the bot says", created and
 * named silently); a per-item response, a prompt or a policy is picked by id, a response's
 * template shown and checked.
 */
export function RefWidget(props: WidgetProps<FieldOf<"ref">>) {
  const { field, value, onChange, path } = props
  const inline = useEditorEnv().inline

  if (field.source === "response" && !field.perItem && inline) {
    return (
      <MessageField
        value={textOf(value)}
        path={path}
        label={field.label}
        testId={testIdOf(path)}
        onPick={(id) => onChange(textValue(id, value))}
      />
    )
  }

  return <RefPicker {...props} />
}

function RefPicker({ field, value, onChange, path, inputId }: WidgetProps<FieldOf<"ref">>) {
  const env = useEditorEnv()
  const refs = useMemo(() => documentRefs(env.spec), [env.spec])
  const options = refOptions(field.source, refs)
  const text = textOf(value)
  const known = text === "" || options.includes(text)
  const template =
    field.source === "response" && known && text ? responseTemplate(env.spec, text) : null
  const check = useLiveCheck(template ? `${template.path}\u0000${template.text}` : null, () =>
    env.checkTemplate({
      text: template?.text ?? "",
      yamlPath: template?.path ?? "<field>",
      locals: field.perItem ? ["item"] : [],
    }),
  )

  return (
    <div>
      <Combo
        id={inputId}
        value={text}
        options={options.map((o) => ({ value: o }))}
        placeholder={`${field.source} id`}
        testId={testIdOf(path)}
        onChange={(t) => onChange(textValue(t, value))}
      />
      {!known && (
        <div className={look.note.warning}>
          no {field.source} {text} in this graph yet (add it under Settings →{" "}
          {REF_SECTION[field.source]})
        </div>
      )}
      {field.source === "response" && (
        <InlineMessage
          value={text}
          path={path}
          testId={testIdOf(path)}
          onPick={(id) => onChange(textValue(id, value))}
        />
      )}
      {template && (
        <div className="template-preview">
          {!env.inline && <pre>{template.text}</pre>}
          <CheckLine state={check} testId={`check-${testIdOf(path)}`} />
        </div>
      )}
    </div>
  )
}

/** A type: one of the engine's, or a type of this graph. */
export function TypeRefWidget({
  field,
  value,
  onChange,
  path,
  inputId,
}: WidgetProps<FieldOf<"typeRef">>) {
  const env = useEditorEnv()
  const local = documentRefs(env.spec).localTypes

  if (!field.localOnly) {
    return (
      <TypeBuilder
        id={inputId}
        value={textOf(value)}
        namedTypes={[...local, ...env.catalog.types.map((t) => t.name)]}
        testId={testIdOf(path)}
        onChange={(t) => onChange(textValue(t, value))}
      />
    )
  }

  const options = local

  return (
    <Combo
      id={inputId}
      value={textOf(value)}
      options={options.map((o) => ({ value: o }))}
      placeholder="local.Type"
      testId={testIdOf(path)}
      onChange={(t) => onChange(textValue(t, value))}
    />
  )
}
