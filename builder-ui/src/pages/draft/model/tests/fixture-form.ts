/** What the test customer form reads and sends: its data checked as JSON, its problems by field. Pure. */
import type { FixtureCreate } from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"

/** A field of the test customer form a save problem can belong to. */
type FixtureField = "id" | "base" | "covers" | "data" | "form"

/** The save problems shown under each field of the test customer form. */
export type FixtureFieldProblems = Record<FixtureField, string[]>

/** A failed save's problems by field: a 422's diagnostics where they point, the rest on the form. */
export function fixtureFieldProblems(cause: unknown): FixtureFieldProblems {
  const fields: FixtureFieldProblems = {
    id: [],
    base: [],
    covers: [],
    data: [],
    form: [],
  }

  if (!isApiError(cause) || cause.status !== 422) return fields

  for (const problem of cause.diagnostics) {
    const path = problem.yaml_path.replace(/^body\./, "")
    const key = problemField({ field: path.split(/[.[]/)[0], code: problem.code })

    fields[key].push(`${path}: ${problem.message}`)
  }

  if (!cause.diagnostics.length || fields.form.length) fields.form.unshift(cause.detail)

  return fields
}

interface ProblemFieldInput {
  field: string | undefined
  code: string
}

/** The form field a problem belongs to: the field its path names, else data or the form. */
function problemField({ field, code }: ProblemFieldInput): FixtureField {
  if (field === "id" || field === "base" || field === "covers" || field === "data") return field

  return code.startsWith("FIXTURE_DATA") ? "data" : "form"
}

/** The customer as saved: the form's values with the id trimmed. */
export function fixtureRequest(value: FixtureCreate): FixtureCreate {
  return { ...value, id: value.id.trim() }
}
