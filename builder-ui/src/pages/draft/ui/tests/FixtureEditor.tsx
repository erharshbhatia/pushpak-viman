import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"

import { useApi } from "@/shared/api/builder/api-context"
import type { Fixture, FixtureCreate } from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"
import { unwrap } from "@/shared/api/builder/http"
import { previewKeys } from "@/shared/api/builder/preview-keys"
import { queryKeys, useFixture } from "@/shared/api/builder/queries"
import { defined } from "@/shared/lib/defined"
import { asObject, isJsonValue } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"

import { fixtureFieldProblems, fixtureRequest } from "../../model/tests/fixture-form"
import { JsonField } from "./JsonField"

/** Adds or changes a test customer: its id, base, the tests it covers and its data. */
export function FixtureEditor({
  fixture,
  fixtures,
  onClose,
  initial,
  note,
}: {
  fixture?: Fixture
  fixtures: readonly Fixture[]
  onClose: () => void
  initial?: Partial<FixtureCreate>
  note?: string
}) {
  const loaded = useFixture(fixture?.id ?? "")

  if (fixture && loaded.isPending) return <p>Loading customer…</p>

  if (fixture && loaded.isError)
    return <ErrorAlert error={loaded.error} title="Could not load the customer" />

  const current = loaded.data?.fixture ?? fixture

  return (
    <FixtureForm
      key={loaded.data?.etag ?? "new"}
      fixture={current}
      etag={loaded.data?.etag}
      fixtures={fixtures}
      onClose={onClose}
      initial={initial}
      note={note}
    />
  )
}

function FixtureForm({
  fixture,
  etag,
  fixtures,
  onClose,
  initial,
  note,
}: {
  fixture?: Fixture
  etag?: string
  fixtures: readonly Fixture[]
  onClose: () => void
  initial?: Partial<FixtureCreate>
  note?: string
}) {
  const api = useApi()
  const client = useQueryClient()
  const [body, setBody] = useState<FixtureCreate>({
    id: fixture?.id ?? initial?.id ?? "",
    base: fixture?.base ?? initial?.base ?? null,
    data: fixture?.data ?? initial?.data ?? {},
  })
  const [covers, setCovers] = useState(
    fixture?.covers.join("\n") ?? initial?.covers?.join("\n") ?? "",
  )
  const [invalidData, setInvalidData] = useState(false)
  const [validJson, setValidJson] = useState(true)
  const save = useMutation({
    mutationFn: () => {
      const request = {
        ...body,
        covers: covers.split("\n").flatMap((line) => {
          const cover = line.trim()

          return cover ? [cover] : []
        }),
      }

      return fixture
        ? unwrap(
            api.updateFixture({
              fixtureId: fixture.id,
              etag: defined(etag, "etag"),
              body: {
                data: request.data,
                base: request.base,
                covers: request.covers,
              },
            }),
          )
        : unwrap(api.createFixture(fixtureRequest(request)))
    },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.fixtures })
      void client.invalidateQueries({ queryKey: previewKeys.options })
      onClose()
    },
  })
  const problems = fixtureFieldProblems(save.error)
  // Valid JSON that is an object, an id, and (when editing) the stored version it changes.
  const canSave = validJson && !invalidData && body.id.trim() !== "" && (!fixture || !!etag)
  const errors = (field: keyof typeof problems) =>
    problems[field].length > 0 && (
      <ul className="settings-error" role="alert" id={`fixture-${field}-errors`}>
        {textKeys(problems[field], (message) => message).map(([key, message]) => (
          <li key={key}>{message}</li>
        ))}
      </ul>
    )

  return (
    <form
      className="settings-panel"
      aria-label={fixture ? "Edit test customer" : "New test customer"}
      onSubmit={(event) => {
        event.preventDefault()

        if (canSave) save.mutate()
      }}
    >
      <h3>{fixture ? "Edit test customer" : "New test customer"}</h3>
      {note && <p className="settings-help">Data needed: {note}</p>}
      <label>
        Customer id{" "}
        <Input
          className="font-regular"
          required
          disabled={!!fixture}
          aria-invalid={problems.id.length > 0 || undefined}
          aria-describedby={problems.id.length ? "fixture-id-errors" : undefined}
          value={body.id}
          onChange={(e) => setBody({ ...body, id: e.target.value })}
        />
      </label>
      {errors("id")}
      <label>
        Covers (one per line){" "}
        <Textarea
          className="min-h-0 resize-y font-regular"
          value={covers}
          aria-invalid={problems.covers.length > 0 || undefined}
          aria-describedby={problems.covers.length ? "fixture-covers-errors" : undefined}
          onChange={(e) => setCovers(e.target.value)}
        />
      </label>
      {errors("covers")}
      <label>
        Start from{" "}
        <OptionSelect
          className="w-full font-regular"
          value={body.base ?? ""}
          aria-invalid={problems.base.length > 0 || undefined}
          aria-describedby={problems.base.length ? "fixture-base-errors" : undefined}
          options={[
            { value: "", label: "No base customer" },
            ...(body.base && !fixtures.some((f) => f.id === body.base)
              ? [{ value: body.base, label: body.base }]
              : []),
            ...fixtures.flatMap((f) =>
              f.id === fixture?.id ? [] : [{ value: f.id, label: f.id }],
            ),
          ]}
          onValueChange={(base) => setBody({ ...body, base: base || null })}
        />
      </label>
      {errors("base")}
      <JsonField
        ariaLabel="Customer data"
        invalid={problems.data.length > 0}
        describedBy={problems.data.length ? "fixture-data-errors" : undefined}
        value={isJsonValue(body.data) ? body.data : {}}
        onValidityChange={setValidJson}
        onChange={(data) => {
          const invalid = data === null || typeof data !== "object" || Array.isArray(data)

          setInvalidData(invalid)

          if (!invalid) setBody({ ...body, data: asObject(data) })
        }}
      />
      {errors("data")}
      {invalidData && <p role="alert">Customer data must be a JSON object.</p>}
      {errors("form")}
      {save.isError && !(isApiError(save.error) && save.error.status === 422) && (
        <ErrorAlert
          error={save.error}
          title={
            isApiError(save.error) && [409, 428].includes(save.error.status)
              ? "Could not save the customer; reload after a conflict"
              : "Could not save the customer"
          }
        />
      )}
      <Button variant="outline" size="sm" type="submit" disabled={save.isPending || !canSave}>
        Save customer
      </Button>
      <Button variant="outline" size="sm" onClick={onClose}>
        Cancel
      </Button>
    </form>
  )
}
