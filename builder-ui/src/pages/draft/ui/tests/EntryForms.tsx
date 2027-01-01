/**
 * A form per script entry kind (graph-format §12): user (says / taps / sends a file),
 * expect (status, cursor, says, never says, saved values, last edge, binding, other root),
 * event (source and status from the event sources), contact, advance, fault, crash. The
 * pickers come from the scenario world (positions, preview options); where a list cannot be
 * worked out, the field takes free text. Every entry can still be edited as JSON ("Advanced"),
 * and one the forms cannot hold opens as JSON.
 */
import { useState } from "react"

import { channelLabel, menuStartWords, nodeName } from "@/entities/flow"
import { advanceText, entryKind, ENTRY_NAMES, typedText } from "@/entities/scenario"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { Input } from "@/shared/ui/input"
import { Label } from "@/shared/ui/label"
import { RadioGroup, RadioGroupItem } from "@/shared/ui/radio-group"

import {
  buttonId,
  entryFits,
  EVENT_KEYS,
  eventPayload,
  hasReading,
  optionalText,
  put,
  textValue,
  userMode,
  withEventPayload,
  withSaid,
  type UserMode,
} from "../../model/tests/forms"
import { tapChoices, type TapChoices } from "../../model/tests/positions"
import { answerWords, tapText, tapValue } from "../../model/tests/taps"
import { type Choice } from "../../model/tests/words"
import { useWorld } from "../../model/tests/world"
import { ExpectForm } from "./ExpectForm"
import { JsonField } from "./JsonField"
import {
  CountInput,
  FormField as Field,
  Group,
  MapRows,
  PickSelect,
  SuggestInput,
  TimeInput,
  TypedValueInput,
} from "./pickers"

/** An entry's row: its kind on the left, its form, then (Advanced) its JSON switch. */
const entryRow = "flex min-w-0 flex-1 items-start gap-3.5"

/** "Customer", "Bot should be", … */
const entryKindClass = "w-26 shrink-0 text-sm leading-9 font-semibold text-text"

/** A line under the customer's answer (where the buttons are, what a tap stores). */
const lineUnder = "basis-full text-xs leading-xs text-text-tertiary"

/** What an entry form edits: the entry, its place in the script and the test around it. */
export interface EntryProps {
  entry: JsonValue
  onChange: (next: JsonValue) => void
  /** The whole script and this entry's index: the position a tap is offered at. */
  script: readonly JsonValue[]
  index: number
  /** The scenario's fixture (the contact entry offers its customers). */
  fixture: string
  /** The test's advanced options are shown: payload fields and "Edit as JSON". */
  advanced?: boolean
}

/** One script entry: its kind, its form, and "Edit as JSON" when the form cannot hold it. */
export function EntryEditor(props: EntryProps) {
  const { entry, onChange } = props
  const kind = entryKind(entry)
  const fits = entryFits(entry)
  const [asJson, setAsJson] = useState(false)
  const toggle = (
    <Button
      variant="ghost"
      size="sm"
      className="shrink-0"
      onClick={() => setAsJson((v) => !v)}
      title="Edit this entry as JSON"
    >
      {asJson ? "Fields" : "Advanced: JSON"}
    </Button>
  )

  if ((asJson && props.advanced) || !fits)
    return (
      <div className={entryRow} data-testid="entry-json">
        <span className={entryKindClass}>{kind ? ENTRY_NAMES[kind] : "Unknown"}</span>
        <JsonField className="flex-1" ariaLabel="entry JSON" value={entry} onChange={onChange} />
        {fits ? (
          toggle
        ) : (
          <span className="w-44 shrink-0 pt-2.5 text-xs leading-xs text-text-tertiary">
            The fields cannot show this entry; edit it as JSON.
          </span>
        )}
      </div>
    )

  const object = asObject(entry)

  return (
    <div className={entryRow} data-testid={`entry-${kind}`}>
      <span className={entryKindClass}>{kind ? ENTRY_NAMES[kind] : ""}</span>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        {kind === "user" && <UserForm {...props} object={object} />}
        {kind === "expect" && (
          <ExpectForm value={asObject(object.expect)} onChange={(v) => onChange({ expect: v })} />
        )}
        {kind === "event" && (
          <EventForm
            value={asObject(object.event)}
            advanced={props.advanced === true}
            onChange={(v) => onChange({ event: v })}
          />
        )}
        {kind === "contact" && (
          <ContactForm
            value={asObject(object.contact)}
            fixture={props.fixture}
            onChange={(v) => onChange({ contact: v })}
          />
        )}
        {kind === "advance" && (
          <TimeInput
            ariaLabel="advance by"
            value={advanceText(object)}
            onChange={(v) => onChange({ advance: v })}
          />
        )}
        {kind === "fault" && (
          <FaultForm value={asObject(object.fault)} onChange={(v) => onChange({ fault: v })} />
        )}
        {kind === "crash" && (
          <span className="text-sm leading-9 text-text-tertiary">
            Restart the worker here (runs once the harness supports it).
          </span>
        )}
      </div>
      {props.advanced && toggle}
    </div>
  )
}

/** One way the customer can answer: the mode and its words in the switch. */
interface ModeChoice {
  mode: UserMode
  label: string
}

/** The ways the customer can answer, as the switch lists them. */
const MODES: ModeChoice[] = [
  { mode: "says", label: "says" },
  { mode: "taps", label: "taps" },
  { mode: "attachment", label: "sends a file" },
]

function UserForm({ object, onChange, script, index }: EntryProps & { object: JsonObject }) {
  const world = useWorld()
  const mode = userMode(object) ?? "says"
  const choices = tapChoices({ script, index, indexes: world.indexes, menu: world.menu })
  const where = tapWhere(choices, world.pathChoices)
  const button = buttonId(object)
  const said = typedText(object.user) ?? ""
  const options = choices.buttons.map((b) => ({ value: b.id, label: b.label }))

  // A recorded tap of a question this form cannot place still reads as the answer.
  if (button && !options.some((o) => o.value === button))
    options.unshift({ value: button, label: menuStartWords(button) ?? answerWords(button) })

  const setMode = (next: UserMode) => {
    if (next === mode) return

    if (next === "says") onChange({ user: "" })
    else if (next === "taps") onChange({ user: { button: choices.buttons[0]?.id ?? "" } })
    else onChange({ user: { attachment: "" } })
  }

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 [&>[data-slot=input]]:min-w-56 [&>[data-slot=input]]:flex-1 [&>[data-slot=select-trigger]]:min-w-56 [&>[data-slot=select-trigger]]:flex-1">
      <RadioGroup
        className="flex w-fit shrink-0 gap-4"
        aria-label="customer input"
        value={mode}
        onValueChange={(next) => {
          const picked = MODES.find((m) => m.mode === next)

          if (picked) setMode(picked.mode)
        }}
      >
        {MODES.map(({ mode: m, label }) => (
          <Label key={m} className="h-9 items-center gap-2 font-regular">
            <RadioGroupItem value={m} aria-label={`customer ${label}`} />
            {label}
          </Label>
        ))}
      </RadioGroup>
      {mode === "says" && (
        <>
          <Input
            className="font-regular"
            aria-label="user says"
            value={said}
            onChange={(e) => onChange(withSaid(object, e.target.value))}
          />
          {hasReading(object) && (
            <span className={lineUnder} data-testid="given-reading">
              The test says how these words are understood, so the AI is not asked.{" "}
              <Button variant="link" size="sm" onClick={() => onChange({ user: said })}>
                Let the AI read them
              </Button>
            </span>
          )}
          {menuStartWords(said) && (
            <span className={lineUnder} data-testid="menu-start-words">
              {" "}
              {menuStartWords(said)}, typed as text: the test runner reads this as words, so the
              test cannot start this way. Choose “taps” and pick the workflow from the menu instead.
            </span>
          )}
        </>
      )}
      {mode === "taps" &&
        (choices.open || options.length === 0 ? (
          <>
            {/* The box shows the button's words, never its id: a typed label
                that matches an offered button stores that button. */}
            <SuggestInput
              ariaLabel="user taps"
              value={tapText(button, options)}
              options={options.map((o) => o.label)}
              mono={false}
              placeholder="the answer"
              onChange={(v) => onChange({ user: { button: tapValue(v, options) } })}
            />
            {button && (
              <span className={lineUnder} data-testid="tap-words">
                {" "}
                taps “{options.find((o) => o.value === button)?.label ?? answerWords(button)}”
              </span>
            )}
          </>
        ) : (
          <PickSelect
            ariaLabel="user taps"
            value={button}
            options={options}
            unknownLabel={`not offered ${where}`}
            onChange={(v) => onChange({ user: { button: v } })}
          />
        ))}
      {mode === "attachment" && (
        <Input
          className="font-mono text-sm font-regular"
          aria-label="user sends file"
          placeholder="fixture_image"
          value={textValue(asObject(object.user).attachment)}
          onChange={(e) => onChange({ user: { attachment: e.target.value } })}
        />
      )}
      {mode === "taps" && (
        <span className={lineUnder} data-testid="tap-position">
          Buttons {where}
          {choices.open ? "; type the answer if it is not listed" : ""}.
        </span>
      )}
    </div>
  )
}

/** Where the offered buttons are: the menu, a step by name, a step not in this workflow, or the question being answered. */
function tapWhere(choices: TapChoices, pathChoices: readonly Choice[]): string {
  if (choices.menu) return "in the menu (this workflow’s topics)"

  if (!choices.cursor) return "of the question the customer is answering"

  if (!choices.at) return `at ‘${nodeName(choices.cursor)}’ (not a step of this workflow)`

  const at = choices.at

  return `at ‘${pathChoices.find((c) => c.value === at.path)?.label ?? nodeName(choices.cursor)}’`
}

function EventForm({
  value,
  onChange,
  advanced,
}: {
  value: JsonObject
  onChange: (next: JsonObject) => void
  advanced: boolean
}) {
  const world = useWorld()
  // Only the systems this workflow hears from, plus the one already chosen.
  const all = world.options?.event_sources ?? []
  const own = all.filter((s) => world.eventSources.includes(s.name) || s.name === value.source)
  const sources = own.length ? own : all
  const source = textValue(value.source)
  const statuses = world.statusChoices(source)
  const set = (key: string, v: JsonValue | undefined) =>
    onChange(put({ object: value, key, value: v }))
  const key = textValue(value.key)

  return (
    <div className="grid grid-cols-2 gap-3.5">
      <Field label="From" help="The system the update comes from.">
        {sources.length ? (
          <PickSelect
            ariaLabel="event source"
            value={source}
            options={sources.map((s) => ({ value: s.name, label: world.sourceLabel(s.name) }))}
            onChange={(v) => set("source", v)}
          />
        ) : (
          <Input
            className="font-mono text-sm font-regular"
            aria-label="event source"
            value={source}
            onChange={(e) => set("source", e.target.value)}
          />
        )}
      </Field>
      <Field label="Status">
        {statuses.length ? (
          <PickSelect
            ariaLabel="event status"
            empty="—"
            value={textValue(value.status)}
            options={statuses}
            onChange={(v) => set("status", optionalText(v))}
          />
        ) : (
          <Input
            className="font-mono text-sm font-regular"
            aria-label="event status"
            value={textValue(value.status)}
            onChange={(e) => set("status", optionalText(e.target.value))}
          />
        )}
      </Field>
      <Field label="About" help="Which record the update is for.">
        <span className="text-sm leading-sm text-text-secondary" data-testid="event-about">
          {key && !key.startsWith("$")
            ? "A fixed record (set in Advanced: JSON)"
            : "The record this test created (automatic)"}
        </span>
      </Field>
      {(advanced || Object.keys(eventPayload(value)).length > 0) && (
        <Group label="Payload">
          <MapRows
            value={eventPayload(value)}
            keyLabel="payload field"
            keyOptions={[]}
            reserved={EVENT_KEYS}
            emptyValue=""
            addLabel="+ payload field"
            onChange={(p) => onChange(withEventPayload({ event: value, payload: p ?? {} }))}
            renderValue={({ value: v, set: setValue, key: field }) => (
              <TypedValueInput label={`payload ${field}`} value={v} onChange={setValue} />
            )}
          />
        </Group>
      )}
    </div>
  )
}

/** Which chat the customer writes from, as a form. */
export function ContactForm({
  value,
  fixture,
  onChange,
  entry = true,
}: {
  value: JsonObject
  fixture: string
  onChange: (next: JsonObject) => void
  /** A script entry (conversation, new) rather than the scenario's starting contact. */
  entry?: boolean
}) {
  const world = useWorld()
  const set = (key: string, v: JsonValue | undefined) =>
    onChange(put({ object: value, key, value: v }))
  // The starting contact and a contact entry in the same card get distinct names.
  const prefix = entry ? "switch" : "contact"
  // Without test data chosen, only the customers of test data made for this workflow.
  const customers = (world.options?.customers ?? []).filter((c) =>
    fixture ? c.fixture === fixture : world.fixtures.includes(c.fixture),
  )
  // The customer by name; the number itself is never shown.
  const mobiles = customersByNumber(customers)
  const channel = textValue(value.channel).toUpperCase() || "CLI"

  return (
    <div className="grid grid-cols-2 gap-3.5">
      <Field label="Channel">
        {/* Where customers are: the test console only for a test that already uses it. */}
        <PickSelect
          ariaLabel={`${prefix} channel`}
          value={channel}
          options={world.channels.flatMap((c) =>
            c !== "CLI" || channel === "CLI"
              ? [{ value: c, label: c === "CLI" ? "Test console" : channelLabel(c) }]
              : [],
          )}
          onChange={(v) => set("channel", v)}
        />
      </Field>
      <Field label="Customer" help={mobiles.length ? "A customer of the test data." : undefined}>
        {mobiles.length ? (
          <PickSelect
            ariaLabel={`${prefix} mobile`}
            empty="—"
            value={textValue(value.mobile)}
            options={mobiles}
            unknownLabel="not in this test data"
            onChange={(v) => set("mobile", optionalText(v))}
          />
        ) : (
          <Input
            className="font-mono text-sm font-regular"
            aria-label={`${prefix} mobile`}
            value={textValue(value.mobile)}
            onChange={(e) => set("mobile", optionalText(e.target.value))}
          />
        )}
      </Field>
      {entry && (
        <>
          <Field label="Conversation" help="Name it to come back to it later (optional).">
            <Input
              className="font-mono text-sm font-regular"
              aria-label="switch conversation"
              value={textValue(value.conversation)}
              onChange={(e) => set("conversation", optionalText(e.target.value))}
            />
          </Field>
          <Label className="h-control items-center gap-2 self-end font-regular">
            <Checkbox
              aria-label="switch new conversation"
              checked={value.new === true}
              onCheckedChange={(checked) => set("new", checked ? true : undefined)}
            />{" "}
            Open a new conversation
          </Label>
        </>
      )}
    </div>
  )
}

function FaultForm({
  value,
  onChange,
}: {
  value: JsonObject
  onChange: (next: JsonObject) => void
}) {
  const world = useWorld()
  const set = (key: string, v: JsonValue | undefined) =>
    onChange(put({ object: value, key, value: v }))

  return (
    <div className="grid grid-cols-2 gap-3.5">
      <Field label="Tool operation">
        <SuggestInput
          ariaLabel="fault tool"
          value={textValue(value.tool)}
          options={world.tools}
          onChange={(v) => set("tool", v)}
        />
      </Field>
      <Field label="Fault kind">
        <SuggestInput
          ariaLabel="fault kind"
          value={textValue(value.kind)}
          options={["timeout", "error"]}
          onChange={(v) => set("kind", v)}
        />
      </Field>
      <Field label="Times">
        <CountInput
          ariaLabel="fault times"
          min={1}
          value={value.times ?? 1}
          onChange={(n) => set("times", n)}
        />
      </Field>
    </div>
  )
}

/** One choice per customer number, labelled with every customer name it has, in list order. */
function customersByNumber(customers: readonly { user_key: string; label: string }[]): Choice[] {
  const labels = new Map<string, string[]>()

  for (const c of customers) {
    const names = labels.get(c.user_key)

    if (names) names.push(c.label)
    else labels.set(c.user_key, [c.label])
  }

  return [...labels].map(([number, names]) => ({ value: number, label: names.join(", ") }))
}
