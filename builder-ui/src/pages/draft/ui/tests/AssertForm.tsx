/**
 * The end-of-scenario checks (graph-format §12 `assert`), a form for each key the
 * simulator supports: outcome, outcomes of other root graphs, visited (in order), visit counts,
 * tool calls, policy decisions, records created. JSON stays
 * as "Advanced", and opens by itself only for an assert the form cannot hold.
 */
import { CaretRightIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { useToolsByName, humanize } from "@/entities/flow"
import { card, foldSummary } from "@/features/check-run"
import { cn } from "@/shared/lib/cn"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { assertFits, CREATED_KINDS, put, scalarText, withCreated } from "../../model/tests/forms"
import { useWorld } from "../../model/tests/world"
import { JsonField } from "./JsonField"
import {
  CountInput,
  FormField as Field,
  Group,
  ListRows,
  MapRows,
  PickSelect,
  SuggestInput,
  type ValueRow,
} from "./pickers"

/** A count box for each row of a count table (`visit_count`, `tool_calls`, `created`). */
function count(label: string) {
  return ({ value: v, set: setValue, key }: ValueRow) => (
    <CountInput ariaLabel={`${label} ${key}`} value={v} onChange={setValue} />
  )
}

/** The end-of-scenario checks as a form, with JSON as "Advanced". */
export function AssertForm({
  value,
  onChange,
}: {
  value: JsonValue | undefined
  onChange: (next: JsonObject | undefined) => void
}) {
  const world = useWorld()
  const tools = useToolsByName()
  const assert = asObject(value)
  const fits = assertFits(value)
  const [asJson, setAsJson] = useState(false)
  const emit = (next: JsonObject) => onChange(Object.keys(next).length ? next : undefined)
  const set = (key: string, v: JsonValue | undefined) =>
    emit(put({ object: assert, key, value: v }))

  if (asJson || !fits)
    return (
      <div
        className={cn(card, "flex flex-col items-start gap-2 px-4 py-3.5")}
        data-testid="assert-json"
      >
        <JsonField
          className="w-full"
          ariaLabel="assert JSON"
          value={assert}
          onChange={(v) => onChange(asObject(v))}
        />
        {fits ? (
          <Button variant="ghost" size="sm" onClick={() => setAsJson(false)}>
            Fields
          </Button>
        ) : (
          <span className="text-xs leading-xs text-text-tertiary">
            The fields cannot show these checks; edit them as JSON.
          </span>
        )}
      </div>
    )

  const nodeHelp = "The cards the conversation should pass through, in this order."
  const expertSet = ["outcomes", "visited", "visit_count", "decisions", "created"].some(
    (k) => assert[k] !== undefined,
  )

  return (
    <div className={cn(card, "flex flex-col gap-4 px-4 py-3.5")} data-testid="assert-form">
      <div className="w-full max-w-90">
        <Field
          label="Should end with"
          help={
            world.kind === "SUBGRAPH"
              ? "How the workflow that uses this subgraph ends."
              : "One of this workflow’s endings."
          }
        >
          {world.kind === "ROOT" && world.outcomeChoices.length > 0 ? (
            <PickSelect
              ariaLabel="assert outcome"
              empty="— any ending —"
              value={typeof assert.outcome === "string" ? assert.outcome : ""}
              options={world.outcomeChoices}
              unknownLabel="not an ending of this workflow"
              onChange={(v) => set("outcome", v.trim() ? v : undefined)}
            />
          ) : (
            <SuggestInput
              ariaLabel="assert outcome"
              value={typeof assert.outcome === "string" ? assert.outcome : ""}
              options={[]}
              onChange={(v) => set("outcome", v.trim() ? v : undefined)}
            />
          )}
        </Field>
      </div>
      <Group
        label="System actions"
        help="How often each system action this workflow uses ran in the test."
      >
        <MapRows
          testId="assert-tool-calls"
          value={assert.tool_calls}
          keyLabel="tool operation"
          keyOptions={world.tools.map((t) => ({
            value: t,
            label: tools.get(t)?.title ?? humanize(t),
          }))}
          pickKeys
          emptyValue={1}
          addLabel="+ action"
          onChange={(v) => set("tool_calls", v)}
          renderValue={count("calls of")}
        />
      </Group>
      {/* Expert checks, folded: open by themselves when one is set. */}
      <details className="group [&>fieldset]:mt-3.5" data-testid="assert-advanced" open={expertSet}>
        <summary className={foldSummary}>
          <CaretRightIcon aria-hidden="true" />
          More checks (for developers)
        </summary>
        <Group
          label="How other workflows ended"
          help="For tests that start two workflows (one row per workflow)."
        >
          <MapRows
            testId="assert-outcomes"
            value={assert.outcomes}
            keyLabel="root graph"
            keyOptions={world.roots.filter((r) => r !== world.graphId)}
            emptyValue=""
            addLabel="+ root graph outcome"
            onChange={(v) => set("outcomes", v)}
            renderValue={({ value: v, set: setValue, key }) => (
              <SuggestInput
                ariaLabel={`outcome of ${key}`}
                value={scalarText(v)}
                options={[]}
                onChange={setValue}
              />
            )}
          />
        </Group>
        <Group label="Cards it passed (in this order)" help={nodeHelp}>
          <ListRows
            value={assert.visited}
            itemLabel="visited node"
            options={world.pathChoices}
            addLabel="+ visited node"
            onChange={(v) => set("visited", v)}
          />
        </Group>
        <Group
          label="How often a card ran"
          help="A question asked and answered counts twice, and so does a reusable part."
        >
          <MapRows
            testId="assert-visit-counts"
            value={assert.visit_count}
            keyLabel="visit count node"
            keyOptions={world.pathChoices}
            emptyValue={1}
            addLabel="+ visit count"
            onChange={(v) => set("visit_count", v)}
            renderValue={count("visits of")}
          />
        </Group>
        <Group label="Rules tables" help="Which rule each rules table chose last.">
          <MapRows
            testId="assert-decisions"
            value={assert.decisions}
            keyLabel="policy"
            keyOptions={[...world.policies.keys()].toSorted()}
            emptyValue=""
            addLabel="+ decision"
            onChange={(v) => set("decisions", v)}
            renderValue={({ value: v, set: setValue, key }) => {
              const rules = world.policies.get(key) ?? []

              return rules.length ? (
                <PickSelect
                  ariaLabel={`rule of ${key}`}
                  value={scalarText(v)}
                  options={rules}
                  onChange={setValue}
                />
              ) : (
                <SuggestInput
                  ariaLabel={`rule of ${key}`}
                  value={scalarText(v)}
                  options={[]}
                  onChange={setValue}
                />
              )
            }}
          />
        </Group>
        <Group label="Records the test systems created" help="By kind, during the test.">
          <MapRows
            testId="assert-created"
            value={asObject(assert.created)}
            keyLabel="record kind"
            keyOptions={CREATED_KINDS}
            emptyValue={1}
            addLabel="+ record count"
            onChange={(v) => emit(withCreated({ assert, created: v ?? {} }))}
            renderValue={count("created")}
          />
        </Group>
        <Button
          variant="ghost"
          size="sm"
          className="mt-3.5"
          onClick={() => setAsJson(true)}
          title="Edit the checks as JSON"
        >
          Edit as JSON
        </Button>
      </details>
    </div>
  )
}
