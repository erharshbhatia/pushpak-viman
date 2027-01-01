/**
 * Editors for the dialogue node types: COLLECT, CONFIRM, CHOOSE, INFORM, RESPOND (§6.4), in
 * plain words: the message first ("What the bot asks",
 * a plain box), then the answers or the kind of answer; the result is saved automatically
 * under the step's name; rarely needed settings sit under the panel's More options.
 */
import { useId, useState } from "react"

import { NODE_SUMMARIES, humanise } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { isOneOf } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { chooseExitLabels } from "../../../model/editors/answers/answers"
import {
  itemFields,
  pickList,
  savedLists,
  setChooseMode,
  startLookupMode,
  typesAnswers,
  type ItemField,
  type SavedList,
} from "../../../model/editors/answers/choose-mode"
import { withSaveTarget } from "../../../model/editors/autofill/save-slot"
import { useNodeWriter } from "../../../model/editors/autofill/use-auto-save"
import { useEditorEnv } from "../../../model/editors/env"
import { PROMPT, PROMPT_TTL, QUESTION_FIELDS, SAVE_AS } from "../../../model/editors/nodes/fields"
import { useWordedScope } from "../../../model/editors/scope"
import type { FieldDef, NodeEditorProps } from "../../../model/editors/types"
import {
  applyCollectPreset,
  COLLECT_PRESETS,
  collectPreset,
  DEFAULT_TRIES,
  EXTRACT_WORDS,
  followSaveAs,
  matchCollectPreset,
  slotNameFrom,
  type Extract,
} from "../../../model/values/collect-presets"
import { AnswersEditor } from "../answers/AnswersEditor"
import { ChooseExits } from "../answers/ChooseExits"
import { ExtraButtons } from "../answers/ExtraButtons"
import { FieldsForm } from "../FieldsForm"
import { MessageField } from "../inline/MessageField"
import { defineEditor } from "./define"

/** A COLLECT with no kind of answer yet starts as free text. */
function isUnset(config: JsonObject): boolean {
  return Object.keys(asObject(config.slot)).length === 0
}

function isCustom(config: JsonObject): boolean {
  return !isUnset(config) && matchCollectPreset(config) === null
}

const EXTRACT_KINDS = ["auto", "pattern", "model", "none"] as const satisfies readonly Extract[]

/** A stored `slot.extract` in plain words; '' for a value the engine does not know. */
function extractWords(extract: JsonValue): string {
  return isOneOf(EXTRACT_KINDS, extract) ? EXTRACT_WORDS[extract] : ""
}

const RETRY_LABEL = "On a wrong answer say…"
const TRIES_LABEL = "Tries before giving up"

/** What a question does with a value it was handed at the start (`when_known`). */
const WHEN_KNOWN: FieldDef = {
  kind: "object",
  path: ["when_known"],
  label: "When the answer is already known",
  advanced: true,
  newValue: { mode: "confirm", confirm_prompt: "" },
  fields: [
    {
      kind: "enum",
      path: ["mode"],
      label: "Then",
      help: "skip — use it without asking. confirm — ask the customer whether to keep it.",
    },
    {
      kind: "ref",
      source: "response",
      path: ["confirm_prompt"],
      label: "Keep-or-change question",
      help: "Needed for confirm; leave empty for skip.",
    },
    {
      kind: "cel",
      path: ["from"],
      label: "Read it from",
      placeholder: "e.g. input.account_id",
      help: "Empty: the value this step saves into.",
    },
  ],
}

const COLLECT_FIELDS: readonly FieldDef[] = [
  PROMPT,
  PROMPT_TTL,
  {
    kind: "refMap",
    source: "response",
    integerKeys: true,
    path: ["retry_prompts"],
    label: RETRY_LABEL,
    keyLabel: "try",
    visible: () => false,
  },
  {
    kind: "refMap",
    source: "response",
    integerKeys: true,
    path: ["retry_prompts"],
    label: "A different message per try",
    keyLabel: "try",
    advanced: true,
  },
  {
    kind: "object",
    path: ["slot"],
    label: "How to read the answer",
    reveal: "Read with a custom pattern and check",
    visible: isCustom,
    fields: [
      { kind: "text", path: ["name"], label: "Name" },
      { kind: "typeRef", path: ["type"], label: "Type" },
      {
        kind: "enum",
        path: ["extract"],
        label: "Extract",
        help: `auto — ${EXTRACT_WORDS.auto} pattern — ${EXTRACT_WORDS.pattern} model — ${EXTRACT_WORDS.model} none — ${EXTRACT_WORDS.none}`,
      },
      {
        kind: "text",
        path: ["pattern"],
        label: "Pattern (regex)",
        placeholder: "e.g. AK-\\d{4}",
      },
      {
        kind: "cel",
        path: ["validate"],
        label: "Validate",
        locals: ["value"],
        help: "Sees the candidate as value.",
      },
    ],
  },
  { kind: "enumList", path: ["accept"], label: "The customer may send", visible: isCustom },
  {
    kind: "value",
    expectedType: "int",
    modes: ["number", "param", "formula"],
    path: ["max_attempts"],
    label: TRIES_LABEL,
    visible: () => false,
  },
  {
    kind: "value",
    expectedType: "int",
    modes: ["number", "param", "formula"],
    path: ["max_attempts"],
    label: "Tries (from a parameter or a formula)",
    help: "After the last try the step takes its “after the last wrong try” way out.",
    advanced: true,
  },
  WHEN_KNOWN,
  SAVE_AS,
]

/** The one response every retry uses, or '' (none) — null when tries have different messages. */
function uniformRetry(config: JsonObject): string | null {
  const ids = [...new Set(Object.values(asObject(config.retry_prompts)).map(String))]

  if (ids.length === 0) return ""

  return ids.length === 1 ? defined(ids[0], "ids[0]") : null
}

function triesOf(config: JsonObject): number {
  return typeof config.max_attempts === "number" && config.max_attempts >= 1
    ? config.max_attempts
    : DEFAULT_TRIES
}

/** retry_prompts: tries 2…N all say `responseId`. */
function retryMap(responseId: string, tries: number): JsonObject {
  const out: JsonObject = {}

  for (let attempt = 2; attempt <= tries; attempt++) out[String(attempt)] = responseId

  return out
}

/**
 * COLLECT: the question; the kind of answer (a preset — the regex and the check stay hidden
 * unless "Custom"); "On a wrong answer say…"; the tries (3 by default). The slot is named
 * after the step and saved automatically; presets for personal data mark it as such.
 */
function CollectEditor({ nodeId, config, onChange }: NodeEditorProps) {
  const presetId = useId()
  const env = useEditorEnv()
  const write = useNodeWriter(onChange)
  const matched = matchCollectPreset(config)
  const unset = isUnset(config)
  const preset =
    matched?.preset ??
    (unset ? defined(collectPreset("free_text"), 'collectPreset("free_text")') : null)
  // The limit as typed (a half-typed one is not a valid limit yet), per node.
  const [typed, setTyped] = useState({ nodeId, text: matched?.limit ?? "" })

  if (typed.nodeId !== nodeId) setTyped({ nodeId, text: matched?.limit ?? "" })

  const limit = typed.text
  const setLimit = (text: string) => setTyped({ nodeId, text })
  const extract = asObject(config.slot).extract ?? "auto"
  const retry = uniformRetry(config)

  /** Every edit: a kind of answer (free text when none), 3 tries, the slot named after the step. */
  const apply = (next: JsonObject, personal = false) => {
    let out = withSaveTarget({
      nodeId,
      nodeType: "COLLECT",
      config: followSaveAs({ before: config, after: next }),
      spec: env.spec,
    })

    if (isUnset(out))
      out = applyCollectPreset({
        config: out,
        preset: defined(collectPreset("free_text"), 'collectPreset("free_text")'),
        limit: "",
      })

    if (out.max_attempts === undefined || out.max_attempts === null)
      out = { ...out, max_attempts: DEFAULT_TRIES }

    const slot = asObject(out.slot)

    if (typeof slot.name !== "string" || slot.name === "") {
      out = { ...out, slot: { ...slot, name: slotNameFrom(out.save_as) } }
    }

    const kind = matchCollectPreset(out)?.preset

    write(out, { refresh: true, personal: personal || kind?.personal === true })
  }

  return (
    <>
      <FieldsForm fields={[PROMPT]} scope={config} onChange={(next) => apply(next)} base={[]} />
      <div className="collect-presets field" data-testid="collect-presets">
        <label htmlFor={presetId} className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <span className="field-label">Kind of answer</span>
          <OptionSelect
            id={presetId}
            className="w-full font-regular"
            value={preset?.id ?? "custom"}
            data-testid="collect-preset"
            onValueChange={(next) => {
              const picked = collectPreset(next)

              if (picked)
                apply(
                  applyCollectPreset({ config, preset: picked, limit: "" }),
                  picked.personal === true,
                )
              else if (next === "custom" && preset) {
                // Custom keeps what the preset set, now editable.
                apply({
                  ...applyCollectPreset({ config, preset, limit }),
                  slot: { ...asObject(config.slot), validate: null },
                })
              }

              setLimit("")
            }}
            options={[
              ...COLLECT_PRESETS.map((p) => ({ value: p.id, label: p.label })),
              { value: "custom", label: "Custom (my own pattern and check)" },
            ]}
          />
        </label>
        {preset?.limitLabel && (
          <label className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs leading-xs">
            <span>{preset.limitLabel}</span>
            <Input
              className="font-regular"
              value={limit}
              data-testid="collect-preset-limit"
              onChange={(e) => {
                setLimit(e.target.value)
                apply(applyCollectPreset({ config, preset, limit: e.target.value }))
              }}
            />
          </label>
        )}
        <div className="collect-preset-note" data-testid="collect-preset-note">
          {preset ? `${preset.summary} ` : extractWords(extract)}
          {preset?.personal ? " Saved as personal data." : ""}
        </div>
      </div>
      <div className="field" data-testid="collect-retry">
        <div className="field-head">
          <span className="field-label">{RETRY_LABEL}</span>
        </div>
        {retry === null ? (
          <div className="text-xs leading-xs text-text-tertiary">
            Each try has its own message (More options).
          </div>
        ) : (
          <MessageField
            value={retry}
            path={["retry_prompts"]}
            label={RETRY_LABEL}
            testId="collect-retry-message"
            placeholder="e.g. Sorry, that doesn’t look right. Please try again."
            noReuse
            onPick={(id) => apply({ ...config, retry_prompts: retryMap(id, triesOf(config)) })}
          />
        )}
      </div>
      <div className="field" data-testid="collect-tries">
        <label className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <span className="field-label">{TRIES_LABEL}</span>
          {typeof config.max_attempts === "string" ? (
            <span className="text-xs leading-xs text-text-tertiary">
              from the “{humanise(config.max_attempts.replace(/^params\./, ""))}” setting (More
              options)
            </span>
          ) : (
            <Input
              className="font-regular"
              type="number"
              min={1}
              step={1}
              value={triesOf(config)}
              data-testid="collect-tries-input"
              onChange={(e) => {
                const tries = Math.max(1, Math.round(Number(e.target.value) || DEFAULT_TRIES))
                const next: JsonObject = { ...config, max_attempts: tries }

                if (retry) next.retry_prompts = retryMap(retry, tries)

                apply(next)
              }}
            />
          )}
        </label>
      </div>
      <FieldsForm
        fields={COLLECT_FIELDS.filter((f) => !f.advanced && f !== PROMPT && f.visible)}
        scope={config}
        onChange={(next) => apply(next)}
        base={[]}
      />
    </>
  )
}

/** The COLLECT editor: what the bot asks and the kind of answer it takes. */
export const collectEditor = defineEditor(
  {
    type: "COLLECT",
    summary: NODE_SUMMARIES.COLLECT,
    fields: COLLECT_FIELDS,
  },
  CollectEditor,
)

/** The CONFIRM editor: a yes/no question. */
export const confirmEditor = defineEditor({
  type: "CONFIRM",
  summary: NODE_SUMMARIES.CONFIRM,
  fields: QUESTION_FIELDS,
})

const MESSAGE: FieldDef = {
  kind: "ref",
  source: "response",
  path: ["message"],
  label: "What the bot says",
}

/** The INFORM editor: a message, then the flow goes on. */
export const informEditor = defineEditor({
  type: "INFORM",
  summary: NODE_SUMMARIES.INFORM,
  fields: [MESSAGE],
})

/** The RESPOND editor: a message that waits for the customer's reply. */
export const respondEditor = defineEditor({
  type: "RESPOND",
  summary: NODE_SUMMARIES.RESPOND,
  fields: [MESSAGE],
})

const fromData = (c: JsonObject) => !typesAnswers(c)

const CHOOSE_FIELDS: readonly FieldDef[] = [
  PROMPT,
  PROMPT_TTL,
  {
    kind: "cel",
    path: ["options"],
    label: "The list to choose from",
    placeholder: "a list, e.g. ctx.accounts",
    // Picked from saved lists in the panel (ListPicker); authors never type the expression.
    visible: () => false,
  },
  {
    kind: "cel",
    path: ["option_id"],
    label: "What identifies each one",
    placeholder: "e.g. item.id",
    locals: ["item"],
    // Picked from the list's item fields in the panel (IdentifyPicker); never typed.
    visible: () => false,
  },
  {
    kind: "ref",
    source: "response",
    perItem: true,
    path: ["option_label"],
    label: "What each button says",
    visible: fromData,
  },
  {
    kind: "ref",
    source: "response",
    perItem: true,
    path: ["option_description"],
    label: "A second line under each one (optional)",
    help: "Shown where the channel lists the choices; short lists drawn as buttons have none.",
    advanced: true,
    visible: fromData,
  },
  {
    kind: "stringList",
    itemLabel: "answer",
    path: ["choices"],
    label: "Answers",
    visible: () => false,
  },
  {
    kind: "ref",
    source: "response",
    perItem: true,
    path: ["choice_labels"],
    label: "Answer texts (generated)",
    visible: () => false,
  },
  {
    kind: "objectList",
    path: ["extra_options"],
    label: "Extra buttons with their own way out",
    itemLabel: "extra button",
    newValue: { id: "", label: "" },
    help: "Each adds a way out of its own, e.g. “Main menu”.",
    // Edited as words in the panel (ExtraButtons): ids and responses are generated.
    visible: () => false,
    fields: [
      { kind: "text", path: ["id"], label: "Id" },
      { kind: "ref", source: "response", path: ["label"], label: "Label (response)" },
    ],
  },
  {
    kind: "value",
    modes: ["text", "field", "param", "formula"],
    path: ["first"],
    label: "Put this answer first",
    help: "e.g. the one the customer used last time (empty: none).",
    advanced: true,
  },
  WHEN_KNOWN,
  SAVE_AS,
]

/** "The list to choose from": the saved lists by their plain names (the expression is stored underneath). */
function ListPicker({
  value,
  lists,
  onPick,
}: {
  value: string
  lists: SavedList[]
  onPick: (path: string) => void
}) {
  const listId = useId()
  const known = lists.some((l) => l.path === value)

  return (
    <div className="field">
      <label htmlFor={listId} className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <span className="field-label">The list to choose from</span>
        <OptionSelect
          id={listId}
          className="w-full font-regular"
          value={value}
          data-testid="choose-list"
          onValueChange={onPick}
          options={[
            ...(known ? [] : [{ value, label: value === "" ? "— pick a list —" : value }]),
            ...lists.map((l) => ({ value: l.path, label: l.name })),
          ]}
        />
      </label>
    </div>
  )
}

/** "What identifies each one": the list's item fields by plain name (stored as `item.<field>`). */
function IdentifyPicker({
  value,
  fields,
  onPick,
}: {
  value: string
  fields: ItemField[] | null
  onPick: (path: string) => void
}) {
  const identifyId = useId()

  if (!fields) {
    return (
      <p className="help" data-testid="choose-identify-unknown">
        We don’t know what the items in this list look like, so there is nothing to pick here yet.
      </p>
    )
  }

  const known = fields.some((f) => `item.${f.name}` === value)

  return (
    <div className="field">
      <label htmlFor={identifyId} className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <span className="field-label">What identifies each one</span>
        <OptionSelect
          id={identifyId}
          className="w-full font-regular"
          value={known ? value : ""}
          data-testid="choose-identify"
          onValueChange={onPick}
          options={[
            ...(known ? [] : [{ value: "", label: "— pick one —" }]),
            ...fields.map((f) => ({ value: `item.${f.name}`, label: f.label })),
          ]}
        />
      </label>
    </div>
  )
}

/**
 * CHOOSE: the question, then the answers the author types (the default); "answers from a
 * lookup" is the other way, offered as a link. Each answer's own way out is in "Where it goes".
 */
function ChooseEditor({ config, onChange, nodeId, edges }: NodeEditorProps) {
  const write = useNodeWriter(onChange)
  const env = useEditorEnv()
  const lists = savedLists(useWordedScope())
  const typed = typesAnswers(config)
  const first = lists[0]
  const current = lists.find((l) => l.path === config.options)

  return (
    <div>
      <FieldsForm fields={[PROMPT]} scope={config} onChange={(next) => write(next)} base={[]} />
      {typed ? (
        <AnswersEditor nodeId={nodeId} config={config} write={write} edges={edges} />
      ) : (
        <>
          <ListPicker
            value={typeof config.options === "string" ? config.options : ""}
            lists={lists}
            onPick={(options) => {
              const list = lists.find((l) => l.path === options)

              if (list)
                write(
                  pickList({
                    config,
                    list,
                    fields: itemFields({ list, spec: env.spec, catalogTypes: env.catalog.types }),
                  }),
                )
            }}
          />
          <IdentifyPicker
            value={typeof config.option_id === "string" ? config.option_id : ""}
            fields={
              current
                ? itemFields({ list: current, spec: env.spec, catalogTypes: env.catalog.types })
                : null
            }
            onPick={(option_id) => write({ ...config, option_id })}
          />
          <FieldsForm
            fields={CHOOSE_FIELDS.filter((f) => !f.advanced && f !== PROMPT)}
            scope={config}
            onChange={(next) => write(next)}
            base={[]}
          />
        </>
      )}
      <ExtraButtons nodeId={nodeId} config={config} write={write} edges={edges} />
      {typed && !first ? (
        <p className="help" data-testid="choose-no-list">
          No saved list yet — add a lookup that returns a list first
        </p>
      ) : (
        <Button
          variant="link"
          size="sm"
          data-testid="choose-mode"
          onClick={() =>
            write(
              typed && first
                ? startLookupMode({
                    config,
                    list: first,
                    fields: itemFields({
                      list: first,
                      spec: env.spec,
                      catalogTypes: env.catalog.types,
                    }),
                  })
                : setChooseMode(config, true),
              { refresh: true },
            )
          }
        >
          {typed ? "Use answers from a lookup instead…" : "Type the answers instead"}
        </Button>
      )}
    </div>
  )
}

/** The CHOOSE editor: a question with answers typed or looked up. */
export const chooseEditor = defineEditor(
  {
    type: "CHOOSE",
    summary: NODE_SUMMARIES.CHOOSE,
    fields: CHOOSE_FIELDS,
    // One exit per typed answer (`choice.<value>`), then one per extra option.
    edgeLabels: chooseExitLabels,
    Exits: ChooseExits,
  },
  ChooseEditor,
)
