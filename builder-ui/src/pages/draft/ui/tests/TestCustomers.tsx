import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"

import { usePreviewOptions } from "@/entities/scenario"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { useApi } from "@/shared/api/builder/api-context"
import type { Fixture, FixtureCreate, FixtureDescribe } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { previewKeys } from "@/shared/api/builder/preview-keys"
import { queryKeys, useFixtures } from "@/shared/api/builder/queries"
import { cn } from "@/shared/lib/cn"
import { defined } from "@/shared/lib/defined"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"

import { describeError, fixtureList, validateDescribe } from "../../model/tests/describe-fixture"
import { FixtureEditor } from "./FixtureEditor"

/** What a request from a test asks to edit or add. */
interface CustomerRequest {
  fixture?: string
  initial: Partial<FixtureCreate>
  note?: string
}

interface ActiveFixtureInput {
  editing: Fixture | "new" | null
  closed: boolean
  request: CustomerRequest | undefined
  pending: boolean
  fixtures: readonly Fixture[]
}

/**
 * The customer open in the editor: the one picked, else (until the editor is closed once) the
 * one a request names when the list has loaded, or a new one.
 */
function activeFixture({
  editing,
  closed,
  request,
  pending,
  fixtures,
}: ActiveFixtureInput): Fixture | "new" | null {
  if (editing !== null) return editing

  if (closed || !request || pending) return null

  return fixtures.find((f) => f.id === request.fixture) ?? "new"
}

/** The test customers: the list, and the forms to add, describe or change one. */
export function TestCustomers({
  request,
  embedded = false,
}: {
  request?: CustomerRequest
  /** Inside the Tests tab's section, which names it: no heading of its own. */
  embedded?: boolean
} = {}) {
  const api = useApi()
  const client = useQueryClient()
  const query = useFixtures()
  const options = usePreviewOptions()
  const [editing, setEditing] = useState<Fixture | "new" | null>(null)
  const [closed, setClosed] = useState(false)
  const [deleting, setDeleting] = useState<string | null>(null)
  const [text, setText] = useState("")
  const [base, setBase] = useState("")
  const fixtures = query.data ?? []
  const active = activeFixture({ editing, closed, request, pending: query.isPending, fixtures })
  const invalidate = () => {
    void client.invalidateQueries({ queryKey: queryKeys.fixtures })
    void client.invalidateQueries({ queryKey: previewKeys.options })
  }
  const remove = useMutation({
    mutationFn: (fixture: Fixture) =>
      unwrap(api.deleteFixture({ fixtureId: fixture.id, etag: `"${fixture.revision}"` })),
    onSuccess: () => {
      setDeleting(null)
      invalidate()
    },
  })
  const describe = useMutation({
    mutationFn: () => {
      const body: FixtureDescribe = { description: text.trim() }

      if (base) body.base = base

      return unwrap(api.describeFixture(body))
    },
    onSuccess: (fixture) => {
      invalidate()
      setEditing(fixture)
      setText("")
    },
  })

  return (
    <section className={cn(!embedded && "page", "test-customers")} aria-label="Test customers">
      {!embedded && (
        <h2>
          Test customers{" "}
          <HelpLink
            to={helpRef.topic({ topic: TOPICS.scenarios, anchor: "customers" })}
            label="test customers"
          />
        </h2>
      )}
      <p className="settings-help">
        Reusable customer data for tests and test chats. Built-in customers cannot be changed or
        deleted.
      </p>
      {query.isPending && <p>Loading test customers…</p>}
      {query.isError && <ErrorAlert error={query.error} title="Could not load test customers" />}
      {query.isSuccess && !fixtures.length && !options.data?.fixtures.length && (
        <p>No test customers yet.</p>
      )}
      <ul>
        {fixtureList(options.data?.fixtures ?? [], fixtures).map((row) => (
          <li key={row.id} className="settings-card">
            <strong>{row.label}</strong> <span className="badge">{row.origin}</span>
            {row.readOnly && <span className="muted text-text-tertiary"> Read only</span>}
            {row.fixture && (
              <p>
                Base: {row.fixture.base ?? "none"} · Covers:{" "}
                {row.fixture.covers.join(", ") || "none"} · Added by {row.fixture.created_by} ·
                Revision {row.fixture.revision}
              </p>
            )}
            {!row.readOnly && (
              <div className="settings-row">
                <Button variant="outline" size="sm" onClick={() => setEditing(row.fixture)}>
                  Edit
                </Button>
                <Button variant="outline" size="sm" onClick={() => setDeleting(row.id)}>
                  Delete…
                </Button>
                {deleting === row.id && (
                  <span role="alert">
                    Delete this test customer?
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={remove.isPending}
                      onClick={() => remove.mutate(defined(row.fixture, "row.fixture"))}
                    >
                      Yes, delete
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => setDeleting(null)}>
                      Cancel
                    </Button>
                  </span>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      {remove.isError && (
        <ErrorAlert
          error={remove.error}
          title="Could not delete the customer; reload after a conflict"
        />
      )}
      <Button variant="outline" size="sm" onClick={() => setEditing("new")}>
        New test customer
      </Button>
      {active && (
        <FixtureEditor
          key={active === "new" ? "new" : active.id}
          fixture={active === "new" ? undefined : active}
          initial={request?.initial}
          note={request?.note}
          fixtures={fixtures}
          onClose={() => {
            setEditing(null)
            setClosed(true)
          }}
        />
      )}
      <form
        className="settings-panel"
        onSubmit={(e) => {
          e.preventDefault()

          if (!validateDescribe(text)) describe.mutate()
        }}
      >
        <h3>Describe a test customer</h3>
        <label>
          What customer do you need?{" "}
          <Textarea
            className="min-h-0 resize-y font-regular"
            required
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
        <label>
          Start from{" "}
          <OptionSelect
            className="w-full font-regular"
            value={base}
            options={[
              { value: "", label: "No base customer" },
              ...fixtures.map((f) => ({ value: f.id, label: f.id })),
            ]}
            onValueChange={setBase}
          />
        </label>
        <Button
          variant="outline"
          size="sm"
          type="submit"
          disabled={describe.isPending || !!validateDescribe(text)}
        >
          {describe.isPending ? "Describing…" : "Describe customer"}
        </Button>
        {describe.isError && (
          <p role="alert" className="settings-error">
            {describeError(describe.error)}
          </p>
        )}
      </form>
    </section>
  )
}
