/**
 * One scenario (graph-format §12): id, title, fixture and starting contact (dropdowns from the
 * preview options when engine-api has them), repeat, the script (entries added, edited,
 * reordered, removed, each with its own form, EntryForms) and the end-of-scenario `assert`
 * (AssertForm). Unknown keys are kept; whatever the forms cannot hold opens as JSON.
 */
import { ArrowDownIcon, ArrowUpIcon } from "@phosphor-icons/react"
import { useEffect, useRef, useState } from "react"

import { humanize, Diagnostics, specHeader } from "@/entities/flow"
import {
  fixtureSummary,
  fixtureBase,
  parseFixture,
  type ScenarioFixture,
  ENTRY_KINDS,
  entryKind,
  move,
  newEntry,
  removeAt,
  replaceAt,
  scriptOf,
  type EntryKind,
} from "@/entities/scenario"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import type { Diagnostic } from "@/shared/api/builder/dto"
import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { defined } from "@/shared/lib/defined"
import { isOneOf } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { put, scenarioOwnFits } from "../../model/tests/forms"
import { withTitle } from "../../model/tests/test-list"
import { scenarioFixtures, useWorld } from "../../model/tests/world"
import { Field, RemoveButton, TextInput } from "../settings/widgets"
import { AssertForm } from "./AssertForm"
import { ContactForm, EntryEditor } from "./EntryForms"
import { FixturePicker } from "./FixturePicker"
import { JsonField } from "./JsonField"
import { CountInput, PickSelect } from "./pickers"
import { ScenarioInputs } from "./ScenarioInputs"

/** "Script" and "Assert". */
const heading = "m-0 flex items-center gap-2 text-[15px] leading-5 font-semibold text-text"

/** Delete test…: the outline button in the danger tone. */
const deleteButton = "shrink-0 border-danger-border text-danger-text hover:bg-danger-bg"

/** Move an entry up or down. */
const arrowButton = "text-text-secondary"

/** What "Add" offers, in plain words; the engineering ones come last. */
const ENTRY_LABELS = {
  user: "Customer says or taps…",
  expect: "Bot should be… (a check)",
  advance: "Time passes…",
  event: "A system sends an update…",
  fault: "Advanced: a system fails",
  contact: "Advanced: switch to another chat",
  crash: "Advanced: restart the worker",
} satisfies Record<EntryKind, string>

/** No other tests: one shared empty list, so the default is the same value on every render. */
const NO_OTHERS: readonly JsonValue[] = []

/** No spec given: one shared empty document. */
const NO_SPEC: JsonObject = {}

/** A string field's text, or "" when it is not a string. */
function textOf(v: JsonValue | undefined): string {
  return typeof v === "string" ? v : ""
}

/** One test as forms: who, the script, and the end-of-scenario checks. */
export function ScenarioEditor({
  scenario,
  index,
  others = NO_OTHERS,
  onChange,
  onRemove,
  diagnostics,
  focusEntry,
  spec = NO_SPEC,
}: {
  scenario: JsonValue
  index: number
  /** The other tests (a generated id stays unique among them). */
  others?: readonly JsonValue[]
  onChange: (next: JsonObject) => void
  onRemove: () => void
  diagnostics: readonly Diagnostic[]
  focusEntry?: number | null
  spec?: JsonObject
}) {
  const world = useWorld()
  const [adding, setAdding] = useState<EntryKind>("user")
  const [advanced, setAdvanced] = useState(false)
  const script = scriptOf(scenario)
  const rows = useRowKeys(script.length)
  const root = useRef<HTMLDivElement>(null)
  const s = asObject(scenario)
  const contact = asObject(s.contact)
  const fixture = fixtureBase(s.fixture) ?? ""
  // The test data made for this workflow, and the one already chosen.
  const fixtures = scenarioFixtures(world, scenario).map(
    (id) => world.options?.fixtures.find((f) => f.id === id) ?? { id, title: humanize(id) },
  )

  useEffect(() => {
    if (focusEntry === undefined) return

    const item = root.current?.querySelector<HTMLElement>(
      `[data-diagnosis-entry="${focusEntry === null ? "assert" : focusEntry}"]`,
    )

    item?.scrollIntoView({ block: "center" })
    item?.focus({ preventScroll: true })
  }, [focusEntry])

  const setScript = (next: JsonValue[]) => onChange({ ...s, script: next })
  const pickFixture = (value: ScenarioFixture | null) => {
    const id = fixtureBase(value ?? undefined)
    let next = put({ object: s, key: "fixture", value: value ?? undefined })
    // The mobile follows the fixture unless it is already one of the fixture's customers.
    const customers = (world.options?.customers ?? []).filter((c) => c.fixture === id && c.user_key)

    if (customers.length && !customers.some((c) => c.user_key === contact.mobile))
      next = put({
        object: next,
        key: "contact",
        value: put({
          object: contact,
          key: "mobile",
          value: defined(customers[0], "customers[0]").user_key,
        }),
      })

    onChange(next)
  }

  if (!scenarioOwnFits(scenario))
    return (
      <div className="settings-card" data-testid="scenario-card">
        <div className="settings-row">
          <span className="settings-help" data-testid="scenario-json">
            The fields cannot show this scenario (an unknown key or an unexpected value); edit it as
            JSON.
          </span>
          <Button
            variant="outline"
            size="sm"
            className={deleteButton}
            data-testid="scenario-delete"
            onClick={onRemove}
          >
            Delete test…
          </Button>
        </div>
        <Diagnostics items={diagnostics} testId="scenario-diagnostics" />
        <JsonField
          ariaLabel="scenario JSON"
          value={scenario}
          onChange={(v) => onChange(asObject(v))}
        />
      </div>
    )

  return (
    <div ref={root} className="settings-card" data-testid="scenario-card">
      <div className="settings-row">
        <Field label="Name">
          <TextInput
            ariaLabel="scenario title"
            value={textOf(s.title)}
            onChange={(v) => onChange(withTitle({ s, title: v, others }))}
          />
        </Field>
        <Button
          variant="outline"
          size="sm"
          className={deleteButton}
          data-testid="scenario-delete"
          aria-label={`Delete test ${index + 1}`}
          onClick={onRemove}
        >
          Delete test…
        </Button>
      </div>
      <Diagnostics items={diagnostics} testId="scenario-diagnostics" />
      {(specHeader(spec).kind === "SUBGRAPH" || s.input !== undefined) && (
        <ScenarioInputs
          spec={spec}
          value={s.input}
          onChange={(input) => onChange(put({ object: s, key: "input", value: input }))}
        />
      )}
      <FixturePicker
        typed={world.fixtures.length === 0}
        storedIds={world.storedFixtures}
        value={parseFixture(s.fixture)}
        options={fixtures.map((f) => ({ value: f.id, label: fixtureSummary(f) }))}
        onChange={pickFixture}
      />
      {/* The channel, the customer's number, the id (made from the name) and repeat runs are
          rarely changed; opening Advanced also shows each entry's
          payload fields and "Edit as JSON". */}
      <details
        className="settings-advanced scenario-advanced"
        data-testid="scenario-advanced"
        open={advanced}
        onToggle={(e) => setAdvanced(e.currentTarget.open)}
      >
        <summary>Advanced</summary>
        <ContactForm
          value={contact}
          fixture={fixture}
          entry={false}
          onChange={(next) =>
            onChange(
              put({
                object: s,
                key: "contact",
                value: Object.keys(next).length ? next : undefined,
              }),
            )
          }
        />
        <div className="settings-grid">
          <Field label="Id" help="Made from the name; change it only if a developer asks.">
            <TextInput
              ariaLabel="scenario id"
              mono
              value={textOf(s.id)}
              onChange={(v) => onChange({ ...s, id: v })}
            />
          </Field>
          <Field label="Repeat" help="Consecutive passing runs it needs (default 1).">
            <CountInput
              ariaLabel="scenario repeat"
              min={1}
              value={s.repeat ?? 1}
              onChange={(n) =>
                onChange(put({ object: s, key: "repeat", value: n > 1 ? n : undefined }))
              }
            />
          </Field>
        </div>
      </details>
      <h3 className={heading}>
        Script{" "}
        <HelpLink
          to={helpRef.topic({ topic: TOPICS.scenarios, anchor: "script" })}
          label="script entries"
        />
      </h3>
      <ol className="script-list">
        {script.map((entry, i) => (
          <li
            key={rows.keys[i]}
            data-diagnosis-entry={i}
            tabIndex={-1}
            className={focusEntry === i ? "diagnosis-entry" : undefined}
            data-testid="script-entry"
            aria-label={`entry ${i + 1}: ${entryKind(entry) ?? "unknown"}`}
          >
            <EntryEditor
              entry={entry}
              script={script}
              index={i}
              fixture={fixture}
              advanced={advanced}
              onChange={(next) => setScript(replaceAt({ items: script, index: i, value: next }))}
            />
            <span className="entry-actions">
              <Button
                variant="ghost"
                size="icon-sm"
                className={arrowButton}
                aria-label="move up"
                disabled={i === 0}
                onClick={() => {
                  rows.moved(i, -1)
                  setScript(move({ items: script, index: i, delta: -1 }))
                }}
              >
                <ArrowUpIcon aria-hidden="true" />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                className={arrowButton}
                aria-label="move down"
                disabled={i === script.length - 1}
                onClick={() => {
                  rows.moved(i, 1)
                  setScript(move({ items: script, index: i, delta: 1 }))
                }}
              >
                <ArrowDownIcon aria-hidden="true" />
              </Button>
              <RemoveButton
                label="Remove entry"
                onClick={() => {
                  rows.removed(i)
                  setScript(removeAt(script, i))
                }}
              />
            </span>
          </li>
        ))}
      </ol>
      <div className="-mt-2 flex flex-wrap items-center gap-2">
        <PickSelect
          ariaLabel="entry kind"
          value={adding}
          options={ENTRY_KINDS.map((k) => ({ value: k, label: ENTRY_LABELS[k] }))}
          onChange={(v) => {
            // Only the entry kinds are offered.
            if (isOneOf(ENTRY_KINDS, v)) setAdding(v)
          }}
        />
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            rows.added()
            setScript([...script, newEntry(adding, world.entryDefaults)])
          }}
        >
          Add entry
        </Button>
      </div>
      <h3 className={heading}>
        Assert{" "}
        <HelpLink
          to={helpRef.topic({ topic: TOPICS.scenarios, anchor: "assert" })}
          label="assert checks"
        />
      </h3>
      <div
        data-diagnosis-entry="assert"
        tabIndex={-1}
        className={focusEntry === null ? "diagnosis-entry" : undefined}
      >
        <AssertForm
          value={s.assert}
          onChange={(next) => onChange(put({ object: s, key: "assert", value: next }))}
        />
      </div>
    </div>
  )
}
