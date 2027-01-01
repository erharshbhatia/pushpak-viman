/**
 * Responses (graph-format §8): per response its mode, and per language and channel its
 * template text (and fallback); LLM_PHRASED responses also take instructions and evidence.
 * Modes show plain names; switching to AI-phrased copies the text into the required fallback
 * when it is empty.
 *
 * In words: each message is titled by the card that says it,
 * in card order; channels have friendly names ("Every channel") and are added from a list;
 * texts show details as chips with the Insert menu (the template text is one switch away for
 * developers); the evidence an AI-phrased message may state is a checklist of saved details.
 */
import { useMemo } from "react"

import {
  useNamedTypes,
  readLabelMap,
  insertableDetails,
  pathName,
  type DetailType,
  mapSection,
  removeEntry,
  withKey,
  SECTION_HELP,
} from "@/entities/flow"
import { HelpLink, helpRef } from "@/features/help"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { languageLabel } from "@/shared/lib/languages"
import { Checkbox } from "@/shared/ui/checkbox"
import { OptionSelect } from "@/shared/ui/option-select"

import {
  channelName,
  messagesByCard,
  titleFromUses,
  usesByMessage,
} from "../../../model/settings/message-labels"
import { MODE_LABELS, withMode } from "../../../model/settings/response-modes"
import {
  definition,
  enumOptions,
  fieldHelp,
  type FieldHelp,
} from "../../../model/settings/schema-help"
import { templatePaths, type TemplateScope } from "../../../model/settings/template-completions"
import { TemplateEditor } from "../TemplateEditor"
import {
  AddEntry,
  Field,
  LanguageName,
  LanguagePicker,
  Panel,
  RemoveButton,
  Select,
  TextInput,
} from "../widgets"
import type { PanelProps } from "./props"

/** No catalog types yet: one array, so memos keyed on the types stay put while they load. */
const NO_TYPES: readonly DetailType[] = []

/** Messages: each one's mode, texts by language and channel, and AI settings. */
export function ResponsesPanel({ spec, onChange, scope }: PanelProps) {
  const named = useNamedTypes()

  const types = named.data ?? NO_TYPES
  const responses = mapSection(spec, "responses")
  const update = (next: JsonObject) =>
    onChange(withKey({ document: spec, key: "responses", value: next }))
  const modes = enumOptions({
    schema: scope.schema,
    name: "ResponseMode",
    fallback: ["TEMPLATE", "LLM_PHRASED"],
  })
  const def = definition(scope.schema, "ResponseSpec")
  const filters = scope.filters
  const templateScope = useMemo<TemplateScope>(
    () => ({
      filters,
      ctx: Object.keys(mapSection(spec, "context")),
      params: Object.keys(mapSection(spec, "params")),
      paths: templatePaths(spec, types),
      types,
    }),
    [filters, spec, types],
  )
  const uses = useMemo(() => usesByMessage(spec), [spec])

  return (
    <Panel
      title="Responses"
      help={SECTION_HELP.responses}
      helpRef={helpRef.section({ section: "responses" })}
    >
      {messagesByCard(spec, uses).map((name) => {
        const response = asObject(responses[name])
        const set = (key: string, value: JsonValue) =>
          update({ ...responses, [name]: { ...response, [key]: value } })
        const phrased = response.mode === "LLM_PHRASED"

        return (
          <div key={name} className="settings-card" data-testid={`response-${name}`}>
            <div className="settings-row">
              <strong
                className="settings-message-title"
                title={name}
                data-testid={`response-${name}-title`}
              >
                {titleFromUses(uses.get(name) ?? [], scope.nodeNames)}
              </strong>
              <HelpLink
                to={helpRef.section({ section: "responses", field: "mode" })}
                label="response mode"
              />
              <Select
                ariaLabel={`${name} mode`}
                value={typeof response.mode === "string" ? response.mode : ""}
                options={modes}
                labels={MODE_LABELS}
                onChange={(v) => update({ ...responses, [name]: withMode(response, v) })}
              />
              <RemoveButton
                onClick={() => update(removeEntry(responses, name))}
                label="Remove response"
              />
            </div>
            <LocalizedTexts
              label="Text"
              field="text"
              value={response.text}
              onChange={(v) => set("text", v)}
              document={spec}
              yamlPath={`responses.${name}.text`}
              scope={templateScope}
              channelsOffered={scope.channels}
            />
            {phrased && (
              <>
                <Field
                  label="Instructions"
                  helpRef={helpRef.section({ section: "responses", field: "instructions" })}
                  help={fieldHelp({ schema: scope.schema, owner: def, field: "instructions" })}
                >
                  <TextInput
                    ariaLabel={`${name} instructions`}
                    multiline
                    value={typeof response.instructions === "string" ? response.instructions : ""}
                    onChange={(v) => set("instructions", v === "" ? null : v)}
                  />
                </Field>
                <Field
                  label="What the AI may state facts from"
                  helpRef={helpRef.section({ section: "responses", field: "evidence" })}
                  help="Tick the saved details the AI may use; anything else it must not state."
                >
                  <EvidenceChecklist
                    name={name}
                    spec={spec}
                    types={types}
                    value={response.evidence}
                    onChange={(v) => set("evidence", v)}
                  />
                </Field>
                <LocalizedTexts
                  label="Fallback (fixed wording)"
                  required
                  help="Sent when the AI wording cannot be used; starts as a copy of the text."
                  field="fallback"
                  value={response.fallback}
                  onChange={(v) => set("fallback", v)}
                  document={spec}
                  yamlPath={`responses.${name}.fallback`}
                  scope={templateScope}
                  channelsOffered={scope.channels}
                />
              </>
            )}
          </div>
        )
      })}
      <AddEntry
        map={responses}
        base="message"
        initial={{
          mode: "TEMPLATE",
          text: { en: { default: "" } },
          evidence: [],
          fallback: null,
          instructions: null,
        }}
        onChange={update}
        label="Add a message"
      />
    </Panel>
  )
}

/** `language → channel → template` (graph-format §8 `LocalizedText`). */
function LocalizedTexts({
  label,
  field,
  value,
  onChange,
  document,
  yamlPath,
  scope,
  channelsOffered,
  required = false,
  help,
}: {
  label: string
  required?: boolean
  help?: string
  /** The response key it edits (and the guide anchor of its "?"). */
  field: "text" | "fallback"
  value: JsonValue | undefined
  onChange: (next: JsonObject | null) => void
  document: JsonObject
  yamlPath: string
  scope: TemplateScope
  /** The tenant's channels (a message may have its own words on one of them). */
  channelsOffered: readonly string[]
}) {
  const languages = asObject(value)
  const update = (next: JsonObject) => onChange(Object.keys(next).length === 0 ? null : next)
  const info: FieldHelp = { required }

  if (help) info.description = help

  return (
    <Field
      label={label}
      helpRef={helpRef.section({ section: "responses", field })}
      group
      help={required || help ? info : undefined}
    >
      <div>
        {Object.entries(languages).map(([language, rawChannels]) => {
          const channels = asObject(rawChannels)
          const setChannels = (next: JsonObject) => update({ ...languages, [language]: next })

          return (
            <div key={language} className="settings-lang">
              <div className="settings-row">
                <LanguageName code={language} />
                <RemoveButton
                  onClick={() => update(removeEntry(languages, language))}
                  label="Remove language"
                />
              </div>
              {Object.entries(channels).map(([channel, text]) => {
                const labels = labelsOnly(text)

                return (
                  <div key={channel} className="settings-channel">
                    {(Object.keys(channels).length > 1 || channel !== "default") && (
                      <div className="settings-row">
                        <span className="text-text-tertiary" data-testid="settings-channel-name">
                          {channelName(channel)}
                        </span>
                        <RemoveButton
                          onClick={() => setChannels(removeEntry(channels, channel))}
                          label="Remove channel"
                        />
                      </div>
                    )}
                    {labels ? (
                      // Answer buttons are a lookup the card writes: show
                      // their words and send the author to the card, never a formula.
                      <p
                        className="settings-help"
                        data-testid={`answer-labels-${yamlPath}.${language}.${channel}`}
                      >
                        Buttons: {labels.join(" · ")}. Change them on the card.
                      </p>
                    ) : (
                      <TemplateEditor
                        value={typeof text === "string" ? text : ""}
                        onChange={(t) => setChannels({ ...channels, [channel]: t })}
                        document={document}
                        yamlPath={`${yamlPath}.${language}.${channel}`}
                        scope={scope}
                        testId={`template-${yamlPath}.${language}.${channel}`}
                        ariaLabel={`${label} in ${languageLabel(language)}${channel === "default" ? "" : `, ${channelName(channel)}`}`}
                        allowSource
                      />
                    )}
                  </div>
                )
              })}
              <ChannelPicker
                present={Object.keys(channels)}
                offered={channelsOffered}
                onAdd={(code) => setChannels({ ...channels, [code]: "" })}
              />
            </div>
          )
        })}
        <LanguagePicker
          present={Object.keys(languages)}
          onAdd={(code) => update({ ...languages, [code]: { default: "" } })}
          testId={`add-language-${yamlPath}`}
        />
      </div>
    </Field>
  )
}

const ONE_OUTPUT_BLOCK = /^\s*\{\{[\s\S]*\}\}\s*$/

/** The labels of a message that is only a lookup of answer labels, else null. */
function labelsOnly(text: JsonValue | undefined): string[] | null {
  if (typeof text !== "string" || !ONE_OUTPUT_BLOCK.test(text)) return null

  const labels = Object.values(readLabelMap(text))

  return labels.length ? labels : null
}

/** "Words for one channel only": the tenant's channels by name, not yet used by this text. */
function ChannelPicker({
  present,
  offered,
  onAdd,
}: {
  present: readonly string[]
  offered: readonly string[]
  onAdd: (code: string) => void
}) {
  const options = offered.filter((c) => !present.includes(c))

  if (options.length === 0) return null

  return (
    <OptionSelect
      className="w-full font-regular"
      aria-label="Different words on one channel"
      data-testid="settings-add-channel"
      value=""
      options={[
        { value: "", label: "Different words on one channel…" },
        ...options.map((c) => ({ value: c, label: channelName(c) })),
      ]}
      onValueChange={(c) => {
        if (c) onAdd(c)
      }}
    />
  )
}

/** The saved details an AI-phrased message may state facts from, as a checklist. */
function EvidenceChecklist({
  name,
  spec,
  types,
  value,
  onChange,
}: {
  name: string
  spec: JsonObject
  types: readonly DetailType[]
  value: JsonValue | undefined
  onChange: (paths: string[]) => void
}) {
  const ticked = Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []
  const details = insertableDetails({ spec, types }).filter((d) => d.group === "saved" && !d.words)
  const known = new Set(details.map((d) => d.path))
  const rows = [
    // Evidence is the value itself: its plain name, without the menu's "(as a code)".
    ...details.map((d) => ({ path: d.path, name: pathName({ path: d.path, spec, types }) })),
    ...ticked.flatMap((p) =>
      known.has(p) ? [] : [{ path: p, name: pathName({ path: p, spec, types }) }],
    ),
  ]

  if (rows.length === 0)
    return <p className="text-text-tertiary">Nothing is saved yet: the AI has no facts to state.</p>

  return (
    <ul className="settings-checklist" data-testid={`response-${name}-evidence`}>
      {rows.map((row) => (
        <li key={row.path}>
          <label>
            <Checkbox
              checked={ticked.includes(row.path)}
              onCheckedChange={(checked) =>
                onChange(checked ? [...ticked, row.path] : ticked.filter((p) => p !== row.path))
              }
            />{" "}
            {row.name}
          </label>
        </li>
      ))}
    </ul>
  )
}
