import { describe, expect, it } from "vitest"

import { fixtureFieldProblems } from "@/pages/draft/model/tests/fixture-form"
import { errorFromResponse, ApiError } from "@/shared/api/builder/errors"

describe("test customer field problems", () => {
  it("groups engine 422 diagnostics next to the affected fields and names nested data paths", () => {
    const diagnostics = [
      ["FIXTURE_BASE", "body.base", "Unknown base customer"],
      ["FIXTURE_DATA", "accounts.0.instances", "Must be a list"],
      ["INVALID", "body.id", "Use a short identifier"],
      ["INVALID", "covers.0", "Must not be blank"],
    ].map(([code, yaml_path, message]) => ({ code, yaml_path, message, severity: "error" }))
    const error = errorFromResponse({
      status: 422,
      statusText: "Unprocessable Entity",
      bodyText: JSON.stringify({ status: 422, title: "Invalid", diagnostics }),
    })

    expect(fixtureFieldProblems(error)).toEqual({
      id: ["id: Use a short identifier"],
      base: ["base: Unknown base customer"],
      covers: ["covers.0: Must not be blank"],
      data: ["accounts.0.instances: Must be a list"],
      form: [],
    })
  })
  it("leaves empty, unknown and non-validation errors to the existing error view", () => {
    for (const error of [
      null,
      new Error("offline"),
      new ApiError({ status: 409, code: "CONFLICT", detail: "Changed" }),
    ]) {
      expect(fixtureFieldProblems(error)).toEqual({
        id: [],
        base: [],
        covers: [],
        data: [],
        form: [],
      })
    }
  })
  it("keeps diagnostic-free 422s at form level without guessing a field from prose", () => {
    const fields = fixtureFieldProblems(
      new ApiError({
        status: 422,
        code: "INVALID",
        detail: "fixture ids must be short identifiers",
      }),
    )

    expect(fields.id).toEqual([])
    expect(fields.form).toEqual(["fixture ids must be short identifiers"])
  })
  it("keeps unmapped validation problems at form level rather than blaming customer data", () => {
    expect(
      fixtureFieldProblems(
        new ApiError({ status: 422, code: "INVALID", detail: "Invalid request" }),
      ).form,
    ).toEqual(["Invalid request"])
    const error = new ApiError({
      status: 422,
      code: "INVALID",
      detail: "Invalid request",
      diagnostics: [
        { code: "INVALID", severity: "error", yaml_path: "body.unknown", message: "Not supported" },
      ],
    })

    expect(fixtureFieldProblems(error).form).toEqual(["Invalid request", "unknown: Not supported"])
    expect(fixtureFieldProblems(error).data).toEqual([])
  })
})
