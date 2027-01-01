/** About (graph header), channels, reply wait, Params, Defaults, Requires, Prompts panels. */

import {
  channelLabel,
  isOffered,
  toggleChannel,
  unknownChannels,
  mapSection,
  paramFromText,
  paramKind,
  removeEntry,
  setField,
  stringList,
  withKey,
  type ParamKind,
  SECTION_HELP,
  specDefaults,
  specHeader,
} from "@/entities/flow"
import { HelpLink, helpRef } from "@/features/help"
import { renameSettingsName } from "@/pages/draft/model/graph/rename"
import { isOneOf } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { OptionSelect } from "@/shared/ui/option-select"

import {
  DURATION_UNITS,
  joinDuration,
  splitDuration,
  type DurationUnit,
} from "../../../model/settings/duration"
import { withTitle } from "../../../model/settings/workflow-title"
import {
  AddEntry,
  Field,
  KeyName,
  NumberInput,
  Panel,
  RemoveButton,
  Select,
  TextInput,
} from "../widgets"
import type { PanelProps } from "./props"

const nullable = (text: string) => (text === "" ? null : text)

const PARAM_KINDS = ["string", "number", "boolean"] as const satisfies readonly ParamKind[]

/** Whether a picked kind is one of the param kinds the picker offers. */
function isParamKind(kind: string): kind is ParamKind {
  return isOneOf(PARAM_KINDS, kind)
}

/** Whether a picked unit is one of the duration units the picker offers. */
function isDurationUnit(unit: string): unit is DurationUnit {
  return isOneOf(DURATION_UNITS, unit)
}

/** A param's value as input text (params are scalars, graph-format §2.5). */
function scalarText(value: JsonValue | undefined): string {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean"
    ? String(value)
    : ""
}

/** "About": the workflow's name, what it does and who looks after it. */
export function GeneralPanel({ spec, onChange }: PanelProps) {
  const header = specHeader(spec).stored
  const set = (key: string, value: JsonObject[string]) =>
    onChange(withKey({ document: spec, key: "graph", value: { ...header, [key]: value } }))
  const text = (key: string) => {
    const value = header[key]

    return typeof value === "string" ? value : ""
  }

  return (
    <div className="settings-grid" data-testid="settings-about-fields">
      <Field
        label="Name"
        helpRef={helpRef.section({ section: "graph", field: "title" })}
        help="What people call this workflow, for example “Report a slow job”."
      >
        <TextInput
          ariaLabel="workflow name"
          value={text("title")}
          onChange={(v) => onChange(withTitle(spec, v))}
        />
      </Field>
      <Field
        label="Owner"
        helpRef={helpRef.section({ section: "graph", field: "owner" })}
        help="The team that looks after it (optional)."
      >
        <TextInput
          ariaLabel="owner"
          value={text("owner")}
          onChange={(v) => set("owner", nullable(v))}
        />
      </Field>
      <Field
        label="What it does"
        helpRef={helpRef.section({ section: "graph", field: "description" })}
        help="One or two sentences (optional)."
      >
        <TextInput
          ariaLabel="description"
          multiline
          value={text("description")}
          onChange={(v) => set("description", nullable(v))}
        />
      </Field>
    </div>
  )
}

/** Params: each name with its kind and value. */
export function ParamsPanel({ spec, onChange }: PanelProps) {
  const params = mapSection(spec, "params")
  const update = (next: JsonObject) =>
    onChange(withKey({ document: spec, key: "params", value: next }))

  return (
    <Panel
      title="Params"
      help={SECTION_HELP.params}
      helpRef={helpRef.section({ section: "params" })}
    >
      <table className="settings-table" data-testid="params-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Kind</th>
            <th>
              Value{" "}
              <HelpLink
                to={helpRef.section({ section: "params", field: "value" })}
                label="param value"
              />
            </th>
            <th />
          </tr>
        </thead>
        <tbody>
          {Object.entries(params).map(([name, value]) => {
            const kind = paramKind(value)

            return (
              <tr key={name}>
                <td>
                  <KeyName
                    name={name}
                    map={params}
                    onRename={(_, to) =>
                      onChange(renameSettingsName({ spec, kind: "params", from: name, to }))
                    }
                    ariaLabel="param name"
                  />
                </td>
                <td>
                  <Select
                    ariaLabel={`${name} kind`}
                    value={kind}
                    options={PARAM_KINDS}
                    onChange={(k) => {
                      if (isParamKind(k))
                        update({ ...params, [name]: paramFromText(scalarText(value), k) })
                    }}
                  />
                </td>
                <td>
                  {kind === "boolean" ? (
                    <Checkbox
                      aria-label={`${name} value`}
                      checked={value === true}
                      onCheckedChange={(checked) => update({ ...params, [name]: checked })}
                    />
                  ) : null}
                  {kind === "number" ? (
                    <NumberInput
                      ariaLabel={`${name} value`}
                      value={typeof value === "number" ? value : 0}
                      onChange={(n) => update({ ...params, [name]: n })}
                    />
                  ) : null}
                  {kind === "string" ? (
                    <TextInput
                      ariaLabel={`${name} value`}
                      mono
                      value={scalarText(value)}
                      onChange={(t) => update({ ...params, [name]: paramFromText(t, kind) })}
                    />
                  ) : null}
                </td>
                <td>
                  <RemoveButton onClick={() => update(removeEntry(params, name))} />
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <AddEntry map={params} base="param" initial="" onChange={update} label="Add param" />
    </Panel>
  )
}

/**
 * "If the customer stops replying, wait [24] [hours]" (`defaults.prompt_ttl`): a number and a
 * unit, never the duration syntax.
 */
export function ReplyWaitPanel({ spec, onChange }: PanelProps) {
  const defaults = specDefaults(spec)
  const stored = typeof defaults.prompt_ttl === "string" ? defaults.prompt_ttl : ""
  const parts = splitDuration(stored)
  const write = (amount: number, unit: DurationUnit) =>
    onChange(
      withKey({
        document: spec,
        key: "defaults",
        value: setField({ object: defaults, key: "prompt_ttl", value: joinDuration(amount, unit) }),
      }),
    )

  return (
    <fieldset
      className="settings-row settings-wait m-0 min-w-0 border-0 p-0"
      aria-label="reply wait"
      data-testid="reply-wait"
    >
      <span>
        If the customer stops replying, wait{" "}
        <HelpLink
          to={helpRef.section({ section: "defaults", field: "prompt_ttl" })}
          label="reply wait"
        />
      </span>
      <NumberInput
        ariaLabel="wait amount"
        value={parts?.amount ?? 24}
        onChange={(n) => write(n, parts?.unit ?? "hours")}
      />
      <OptionSelect
        className="w-full font-regular"
        aria-label="wait unit"
        value={parts?.unit ?? "hours"}
        options={DURATION_UNITS.map((unit) => ({ value: unit, label: unit }))}
        onValueChange={(unit) => {
          if (isDurationUnit(unit)) write(parts?.amount ?? 24, unit)
        }}
      />
      <span>then close the question politely.</span>
      {stored === "" && (
        <span className="text-text-tertiary">(not set yet: 24 hours is suggested)</span>
      )}
    </fieldset>
  )
}

interface SetInput {
  key: string
  value: string
}

/** Where the question goes when the customer stops replying (Advanced): a node, by name. */
export function DefaultsPanel({ spec, onChange, scope }: PanelProps) {
  const defaults = spec.defaults === null || spec.defaults === undefined ? null : specDefaults(spec)
  const set = ({ key, value }: SetInput) =>
    onChange(
      withKey({
        document: spec,
        key: "defaults",
        value: setField({ object: defaults ?? {}, key, value: value === "" ? null : value }),
      }),
    )

  return (
    <div className="settings-grid">
      <Field
        label="When the customer stops replying, go to"
        helpRef={helpRef.section({ section: "defaults", field: "on_prompt_expired" })}
        help="The card that closes the conversation politely."
      >
        <Select
          ariaLabel="on prompt expired"
          allowEmpty
          value={typeof defaults?.on_prompt_expired === "string" ? defaults.on_prompt_expired : ""}
          options={scope.nodeIds}
          labels={scope.nodeNames}
          onChange={(v) => set({ key: "on_prompt_expired", value: v })}
        />
      </Field>
    </div>
  )
}

/** Plain names for the assurance levels (graph-format §2.4). */
const ASSURANCE_LABELS = {
  L0: "Anyone (not identified)",
  L1: "Their phone or chat matches a customer record",
  L2: "Verified with a one-time code",
} satisfies Record<"L0" | "L1" | "L2", string>

/** "Who can use it" (`requires.assurance`, Advanced). */
export function RequiresPanel({ spec, onChange }: PanelProps) {
  const requires =
    spec.requires === null || spec.requires === undefined ? null : asObject(spec.requires)
  const set = (key: string, value: JsonObject[string]) =>
    onChange(withKey({ document: spec, key: "requires", value: { ...requires, [key]: value } }))

  return (
    <div className="settings-grid">
      <Field
        label="Who can use it"
        helpRef={helpRef.section({ section: "requires", field: "assurance" })}
        help="How sure we must be of who the customer is before it starts."
      >
        <Select
          ariaLabel="assurance"
          allowEmpty
          value={typeof requires?.assurance === "string" ? requires.assurance : ""}
          options={Object.keys(ASSURANCE_LABELS)}
          labels={ASSURANCE_LABELS}
          onChange={(v) => set("assurance", v === "" ? null : v)}
        />
      </Field>
    </div>
  )
}

interface ChannelSummaryInput {
  declared: number
  ticked: number
  shown: number
}

/** Where the workflow runs, in words, from how many channels are declared, ticked and shown. */
function channelSummary({ declared, ticked, shown }: ChannelSummaryInput): string {
  if (declared === 0) return "Everywhere, including channels added later."

  // A copy may also list a test-only channel: every channel shown is ticked.
  return ticked === shown ? "On all your channels." : "Only the ticked channels."
}

/**
 * "Where can customers use this?": a checklist of the tenant's channels by
 * friendly name, all ticked by default (an empty list means every channel). A channel name the
 * tenant does not have can only be removed, never typed.
 */
export function ChannelsPanel({ spec, onChange, scope }: PanelProps) {
  const requires = asObject(spec.requires)
  const declared = stringList(requires.channels)
  const all = scope.channels
  const write = (channels: string[]) =>
    onChange(withKey({ document: spec, key: "requires", value: { ...requires, channels } }))
  const unknown = unknownChannels({ declared, known: all })
  const ticked = all.filter((c) => isOffered(declared, c))

  return (
    <fieldset
      className="settings-channels m-0 min-w-0 border-0 p-0"
      aria-label="Where can customers use this?"
      data-testid="channels"
    >
      <span className="settings-label">
        Where can customers use this?{" "}
        <HelpLink
          to={helpRef.section({ section: "requires", field: "channels" })}
          label="channels"
        />
      </span>
      <div className="settings-row">
        {all.map((channel) => {
          const on = isOffered(declared, channel)

          return (
            <label key={channel} className="settings-check">
              <Checkbox
                data-testid={`channel-${channel}`}
                checked={on}
                disabled={on && ticked.length === 1}
                onCheckedChange={(checked) =>
                  write(toggleChannel({ declared, all, channel, on: checked }))
                }
              />{" "}
              {channelLabel(channel)}
            </label>
          )
        })}
      </div>
      <span className="settings-help">
        {channelSummary({ declared: declared.length, ticked: ticked.length, shown: all.length })}
      </span>
      {unknown.length > 0 && (
        <div
          className="rounded-md border border-warning-border bg-warning-bg px-2.5 py-1.5 text-xs leading-xs text-warning-text"
          data-testid="channels-unknown"
        >
          Not one of your channels: {unknown.map((c) => `“${c}”`).join(", ")}.{" "}
          <Button
            variant="outline"
            size="sm"
            onClick={() => write(declared.filter((c) => !unknown.includes(c)))}
          >
            Remove
          </Button>
        </div>
      )}
    </fieldset>
  )
}

/** Prompts: each named prompt's text. */
export function PromptsPanel({ spec, onChange }: PanelProps) {
  const prompts = mapSection(spec, "prompts")
  const update = (next: JsonObject) =>
    onChange(withKey({ document: spec, key: "prompts", value: next }))

  return (
    <Panel
      title="Prompts"
      help={SECTION_HELP.prompts}
      helpRef={helpRef.section({ section: "prompts" })}
    >
      {Object.entries(prompts).map(([name, text]) => (
        <div key={name} className="settings-card">
          <div className="settings-row">
            <KeyName
              name={name}
              map={prompts}
              onRename={(_, to) =>
                onChange(renameSettingsName({ spec, kind: "prompts", from: name, to }))
              }
              ariaLabel="prompt name"
            />
            <RemoveButton onClick={() => update(removeEntry(prompts, name))} />
          </div>
          <TextInput
            ariaLabel={`prompt ${name}`}
            multiline
            value={typeof text === "string" ? text : ""}
            onChange={(v) => update({ ...prompts, [name]: v })}
          />
        </div>
      ))}
      <AddEntry map={prompts} base="prompt" initial="" onChange={update} label="Add prompt" />
    </Panel>
  )
}
