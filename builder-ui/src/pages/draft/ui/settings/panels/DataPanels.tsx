/** Intents, Context, Types and Interface panels. */
import { useState } from "react"

import {
  addIntent,
  examplesOf,
  MENU_LABEL_LANGUAGE,
  menuButtonOf,
  menuLabelOf,
  menuLabelsOf,
  nameOf,
  renameIntent,
  storedMenuLabel,
  withExamples,
  withMenuButton,
  withMenuLabel,
  withMenuLabelIn,
  withoutLanguage,
  listSection,
  mapSection,
  removeEntry,
  splitLines,
  withKey,
  FRESHNESS_CLASSES,
  SECTION_HELP,
  specHeader,
} from "@/entities/flow"
import { HelpLink, helpRef } from "@/features/help"
import { renameSettingsName } from "@/pages/draft/model/graph/rename"
import { CopyInputs } from "@/pages/draft/ui/editors/inline/CopyInputs"
import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { Textarea } from "@/shared/ui/textarea"

import { entryUsing, useLiveMenu, type MenuEntry } from "../../../model/settings/live-menu"
import { definition, enumOptions, fieldHelp } from "../../../model/settings/schema-help"
import {
  AddEntry,
  Field,
  FieldSpecTable,
  KeyName,
  LanguageName,
  LanguagePicker,
  Panel,
  RemoveButton,
  Select,
  StringListInput,
  TextInput,
  TypeInput,
} from "../widgets"
import type { PanelProps } from "./props"

/**
 * "How customers start this": per way to start, what the customer
 * wants (its name), what customers might say by language, and the main-menu label. The intent
 * id and button id are generated and never shown.
 */
export function IntentsPanel({ spec, onChange, scope }: PanelProps) {
  const intents = listSection(spec, "intents")
  const rows = useRowKeys(intents.length)
  const live = useLiveMenu()
  const workflowName = textOf(specHeader(spec).stored.title)
  const update = (next: JsonValue[]) =>
    onChange(withKey({ document: spec, key: "intents", value: next }))
  const patch = (index: number, value: JsonObject) =>
    update(intents.map((it, i) => (i === index ? value : it)))

  return (
    <div className="settings-intents" data-testid="intents">
      {intents.map((raw, index) => {
        const intent = asObject(raw)

        return (
          <IntentCard
            key={rows.keys[index]}
            intent={intent}
            graphId={scope.graphId}
            workflowName={workflowName}
            liveMenu={live.entries}
            onName={(name) => update(renameIntent({ intents, index, name }))}
            onChange={(next) => patch(index, next)}
            onRemove={() => {
              rows.removed(index)
              update(intents.filter((_, i) => i !== index))
            }}
          />
        )
      })}
      <Button
        variant="outline"
        size="sm"
        data-testid="intent-add"
        onClick={() => {
          rows.added()
          update(addIntent(intents, workflowName))
        }}
      >
        {intents.length === 0 ? "Add a way to start" : "Add another way to start"}
      </Button>
    </div>
  )
}

function textOf(value: JsonValue | undefined): string {
  return typeof value === "string" ? value : ""
}

function IntentCard({
  intent,
  graphId,
  workflowName,
  liveMenu,
  onName,
  onChange,
  onRemove,
}: {
  intent: JsonObject
  graphId: string
  workflowName: string
  liveMenu: readonly MenuEntry[]
  onName: (name: string) => void
  onChange: (next: JsonObject) => void
  onRemove: () => void
}) {
  const examples = examplesOf(intent)
  const shown: [string, string[]][] = examples.length > 0 ? examples : [["en", []]]

  return (
    <div className="settings-card" data-testid="intent-card">
      <div className="settings-row">
        <Field
          label="What the customer wants"
          help="A short name, for example “Report a slow job”."
        >
          <TextInput ariaLabel="intent name" value={nameOf(intent)} onChange={onName} />
        </Field>
        <RemoveButton onClick={onRemove} label="Remove this way to start" />
      </div>
      <Field
        label="What customers might say"
        help="One example per line, in each language customers use."
        helpRef={helpRef.section({ section: "intents", field: "examples" })}
        group
      >
        <div>
          {shown.map(([language, lines]) => (
            <div key={language} className="settings-row settings-examples">
              <LanguageName code={language} />
              <Textarea
                className="min-h-0 font-regular"
                aria-label={`examples ${language}`}
                rows={Math.min(6, Math.max(2, lines.length))}
                defaultValue={lines.join("\n")}
                onChange={(e) =>
                  onChange(withExamples({ intent, language, lines: splitLines(e.target.value) }))
                }
              />
              {examples.length > 0 && (
                <RemoveButton
                  onClick={() => onChange(withoutLanguage(intent, language))}
                  label="Remove language"
                />
              )}
            </div>
          ))}
          <LanguagePicker
            present={shown.map(([language]) => language)}
            onAdd={(code) => onChange(withExamples({ intent, language: code, lines: [] }))}
            testId="intent-add-language"
          />
        </div>
      </Field>
      <MenuLabel
        intent={intent}
        graphId={graphId}
        workflowName={workflowName}
        liveMenu={liveMenu}
        onChange={onChange}
      />
    </div>
  )
}

/** WhatsApp's reply-button title limit: a longer label is cut with "…" (V035). */
const MENU_BUTTON_MAX = 20

const SPACES = /\s+/

/** `text` with its spacing collapsed to single spaces, trimmed. */
function spacedWords(text: string): string {
  return text.split(SPACES).filter(Boolean).join(" ")
}

/** `text` as WhatsApp shows it on a menu button (the engine's `clip`). */
function clipped(text: string): string {
  const words = spacedWords(text)

  return words.length <= MENU_BUTTON_MAX
    ? words
    : `${words.slice(0, MENU_BUTTON_MAX - 1).trimEnd()}…`
}

interface ShownMenuLabelInput {
  intent: JsonObject
  onMenu: boolean
  workflowName: string
}

/** The label the field shows: the stored one, else the workflow's name on the menu, else the button's. */
function shownMenuLabel({ intent, onMenu, workflowName }: ShownMenuLabelInput): string {
  const stored = storedMenuLabel(intent)

  if (stored) return stored

  if (onMenu && workflowName.trim()) return workflowName.trim()

  return menuLabelOf(intent)
}

/**
 * "Show on the main menu as [label]": the label is stored
 * as typed (capitals, "/" and all) in the spec, `intents[].menu_label.en`, and customers see it
 * on the menu; the button id is generated. It can be given in other languages too. "Already on
 * the menu" lists the entries live workflows use, to reuse one's wording; a label another live
 * workflow uses is flagged, and one WhatsApp would cut is shown as customers would see it.
 */
function MenuLabel({
  intent,
  graphId,
  workflowName,
  liveMenu,
  onChange,
}: {
  intent: JsonObject
  graphId: string
  workflowName: string
  liveMenu: readonly MenuEntry[]
  onChange: (next: JsonObject) => void
}) {
  const [text, setText] = useState<string | null>(null)
  const onMenu = menuButtonOf(intent) !== ""
  // Without a stored label customers see the workflow's name, so the field does too.
  const shown = text ?? shownMenuLabel({ intent, onMenu, workflowName })
  const clash = entryUsing({
    label: shown,
    entries: liveMenu,
    graphId,
    buttonId: menuButtonOf(intent),
  })
  const others = liveMenu.filter((e) => e.graphId !== graphId)
  const translations = Object.entries(menuLabelsOf(intent)).filter(
    ([language]) => language !== MENU_LABEL_LANGUAGE,
  )

  return (
    <Field
      label="Show on the main menu as"
      help="Optional. Customers see this on the main menu. Leave empty to keep it off the menu."
      helpRef={helpRef.section({ section: "intents", field: "menu_label" })}
    >
      <div className="settings-menu-label">
        <Input
          className="font-regular"
          aria-label="menu label"
          placeholder="e.g. Report a slow job"
          value={shown}
          onChange={(e) => {
            setText(e.target.value)
            onChange(withMenuLabel(intent, e.target.value))
          }}
          onBlur={() => setText(null)}
        />
        {clash && (
          <output
            className="block rounded-md border border-warning-border bg-warning-bg px-2.5 py-1.5 text-xs leading-xs text-warning-text"
            data-testid="menu-label-taken"
          >
            “{clash.label}” is already on the menu for “{clash.workflow}”: customers would see two
            entries that look alike.
          </output>
        )}
        {[[MENU_LABEL_LANGUAGE, shown] as const, ...translations].map(([language, label]) => {
          const cut = clipped(label)

          return cut !== spacedWords(label) ? (
            <output
              key={language}
              className="block rounded-md border border-warning-border bg-warning-bg px-2.5 py-1.5 text-xs leading-xs text-warning-text"
              data-testid="menu-label-long"
            >
              WhatsApp shows at most {MENU_BUTTON_MAX} characters on a menu button, so customers
              there see “{cut}”.
            </output>
          ) : null
        })}
        {onMenu && (
          <div className="settings-menu-translations" data-testid="menu-label-translations">
            {translations.map(([language, label]) => (
              <div key={language} className="settings-row">
                <LanguageName code={language} />
                <Input
                  className="font-regular"
                  aria-label={`menu label ${language}`}
                  value={label}
                  onChange={(e) =>
                    onChange(withMenuLabelIn({ intent, language, label: e.target.value }))
                  }
                />
                <RemoveButton
                  onClick={() => onChange(withMenuLabelIn({ intent, language, label: "" }))}
                  label="Remove this language"
                />
              </div>
            ))}
            <LanguagePicker
              present={[MENU_LABEL_LANGUAGE, ...translations.map(([language]) => language)]}
              onAdd={(code) => onChange(withMenuLabelIn({ intent, language: code, label: shown }))}
              label="Add the label in another language"
              testId="menu-label-add-language"
            />
          </div>
        )}
        {others.length > 0 && (
          <details className="settings-menu-picker" data-testid="menu-picker">
            <summary>Already on the menu ({others.length})</summary>
            <ul>
              {others.map((entry) => (
                <li key={`${entry.graphId}/${entry.buttonId}`}>
                  <Button
                    variant="link"
                    size="sm"
                    data-testid="menu-picker-entry"
                    onClick={() => {
                      setText(null)
                      onChange(
                        withMenuButton({ intent, buttonId: entry.buttonId, label: entry.label }),
                      )
                    }}
                  >
                    {entry.label}
                  </Button>{" "}
                  <span className="text-text-tertiary">({entry.workflow})</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </Field>
  )
}

/** Context: each saved detail with its type, source, freshness and PII flag. */
export function ContextPanel({ spec, onChange, scope }: PanelProps) {
  const context = mapSection(spec, "context")
  const update = (next: JsonObject) =>
    onChange(withKey({ document: spec, key: "context", value: next }))
  const sources = enumOptions({
    schema: scope.schema,
    name: "FactSource",
    fallback: ["ENTERPRISE", "CUSTOMER", "MODEL", "COMPUTED"],
  })
  const def = definition(scope.schema, "ContextSlotSpec")

  return (
    <Panel
      title="Context"
      help={SECTION_HELP.context}
      helpRef={helpRef.section({ section: "context" })}
    >
      <p className="settings-help">
        {fieldHelp({ schema: scope.schema, owner: def, field: "source" }).description}
      </p>
      <table className="settings-table" data-testid="context-table">
        <thead>
          <tr>
            <th>Slot</th>
            <th>
              Type{" "}
              <HelpLink
                to={helpRef.section({ section: "context", field: "type" })}
                label="slot type"
              />
            </th>
            <th>
              Source{" "}
              <HelpLink
                to={helpRef.section({ section: "context", field: "source" })}
                label="slot source"
                testId="help-context-source"
              />
            </th>
            <th>
              Freshness{" "}
              <HelpLink
                to={helpRef.section({ section: "context", field: "freshness" })}
                label="slot freshness"
              />
            </th>
            <th>
              PII{" "}
              <HelpLink
                to={helpRef.section({ section: "context", field: "pii" })}
                label="slot PII"
              />
            </th>
            <th />
          </tr>
        </thead>
        <tbody>
          {Object.entries(context).map(([name, raw]) => {
            const slot = asObject(raw)
            const set = (key: string, value: JsonValue) =>
              update({ ...context, [name]: { ...slot, [key]: value } })

            return (
              <tr key={name}>
                <td>
                  <KeyName
                    name={name}
                    map={context}
                    onRename={(_, to) =>
                      onChange(renameSettingsName({ spec, kind: "context", from: name, to }))
                    }
                    ariaLabel="slot name"
                  />
                </td>
                <td>
                  <TypeInput
                    value={typeof slot.type === "string" ? slot.type : ""}
                    options={scope.typeOptions}
                    onChange={(v) => set("type", v)}
                  />
                </td>
                <td>
                  <Select
                    ariaLabel={`${name} source`}
                    value={typeof slot.source === "string" ? slot.source : ""}
                    options={sources}
                    onChange={(v) => set("source", v)}
                  />
                </td>
                <td>
                  <FreshnessInput
                    value={typeof slot.freshness === "string" ? slot.freshness : ""}
                    onChange={(v) => set("freshness", v === "" ? null : v)}
                  />
                </td>
                <td>
                  <Checkbox
                    aria-label={`${name} pii`}
                    checked={slot.pii === true}
                    onCheckedChange={(checked) => set("pii", checked)}
                  />
                </td>
                <td>
                  <RemoveButton onClick={() => update(removeEntry(context, name))} />
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <AddEntry
        map={context}
        base="slot"
        initial={{ type: "string", source: "COMPUTED", freshness: null, pii: false }}
        onChange={update}
        label="Add slot"
      />
    </Panel>
  )
}

function FreshnessInput({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <>
      <Input
        className="font-mono text-sm font-regular"
        aria-label="freshness"
        list="settings-freshness"
        placeholder="none"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <datalist id="settings-freshness">
        {FRESHNESS_CLASSES.map((f) => (
          <option key={f} value={f}>
            {f}
          </option>
        ))}
      </datalist>
    </>
  )
}

/** Types: each local type with its fields. */
export function TypesPanel({ spec, onChange, scope }: PanelProps) {
  const types = mapSection(spec, "types")
  const update = (next: JsonObject) =>
    onChange(withKey({ document: spec, key: "types", value: next }))

  return (
    <Panel title="Types" help={SECTION_HELP.types} helpRef={helpRef.section({ section: "types" })}>
      {Object.entries(types).map(([name, raw]) => {
        const decl = asObject(raw)

        return (
          <div key={name} className="settings-card">
            <div className="settings-row">
              <span className="text-text-tertiary">local.</span>
              <KeyName
                name={name}
                map={types}
                onRename={(_, to) =>
                  onChange(renameSettingsName({ spec, kind: "types", from: name, to }))
                }
                ariaLabel="type name"
              />
              <HelpLink
                to={helpRef.section({ section: "types", field: "fields" })}
                label="type fields"
              />
              <RemoveButton onClick={() => update(removeEntry(types, name))} label="Remove type" />
            </div>
            <FieldSpecTable
              value={decl.fields}
              typeOptions={scope.typeOptions}
              onChange={(fields) => update({ ...types, [name]: { ...decl, fields } })}
            />
          </div>
        )
      })}
      <AddEntry
        map={types}
        base="NewType"
        initial={{ fields: {} }}
        onChange={update}
        label="Add type"
      />
    </Panel>
  )
}

/** Interface: a reusable part's inputs, outputs and outcomes. */
export function InterfacePanel({ spec, onChange, scope }: PanelProps) {
  const iface =
    spec.interface === null || spec.interface === undefined ? null : asObject(spec.interface)
  const set = (key: string, value: JsonValue) =>
    onChange(withKey({ document: spec, key: "interface", value: { ...iface, [key]: value } }))

  return (
    <Panel
      title="Interface"
      help={SECTION_HELP.interface}
      helpRef={helpRef.section({ section: "interface" })}
    >
      <Field
        label="Inputs"
        helpRef={helpRef.section({ section: "interface", field: "inputs" })}
        group
      >
        <FieldSpecTable
          value={iface?.inputs}
          typeOptions={scope.typeOptions}
          onChange={(v) => set("inputs", v)}
        />
      </Field>
      <CopyInputs spec={spec} onChange={onChange} />
      <Field
        label="Outputs"
        helpRef={helpRef.section({ section: "interface", field: "outputs" })}
        group
      >
        <FieldSpecTable
          value={iface?.outputs}
          typeOptions={scope.typeOptions}
          onChange={(v) => set("outputs", v)}
        />
      </Field>
      <Field
        label="Outcomes"
        helpRef={helpRef.section({ section: "interface", field: "outcomes" })}
        help="Outcome codes callers branch on (SUBGRAPH node edges)."
      >
        <StringListInput
          ariaLabel="outcomes"
          value={iface?.outcomes}
          onChange={(v) => set("outcomes", v)}
        />
      </Field>
    </Panel>
  )
}
