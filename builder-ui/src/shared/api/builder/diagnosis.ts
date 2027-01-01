import type { JsonValue } from "@/shared/lib/json"

import type { components } from "./schema"

type Schemas = components["schemas"]
export type DiagnosisOutcome = Schemas["DiagnosisOutcome"]
export type DiagnosisBlame = Schemas["Blame"]
export type Category = Schemas["DiagnosisCategory"]
export type FixAction = Schemas["FixAction"]
export type DiagnosisSummary = Schemas["DiagnosisSummary"]
export type DiagnosisRoute = Schemas["DiagnosisRoute"]

/** A fix as `readDiagnosis` leaves it: every target field optional. */
export type Fix = Omit<Schemas["Fix"], "target"> & {
  target: {
    [K in Exclude<keyof Schemas["FixTarget"], "entry_index" | "suggested_value">]?: Exclude<
      Schemas["FixTarget"][K],
      null
    >
  } & {
    entry_index?: number | null
    suggested_value?: JsonValue
  }
}
export type DiagnosisStep = Required<Omit<Schemas["DiagnosisStep"], "location">> & {
  location: (Omit<Schemas["DiagnosisLocation"], "line"> & { line: number | null }) | null
}
/**
 * A diagnosis as `readDiagnosis` leaves it: optional fields filled in, unknown categories kept as
 * text, and a check's `expected` and `actual` as any JSON.
 */
export type Diagnosis = Omit<Schemas["Diagnosis"], "category" | "step" | "evidence" | "fixes"> & {
  category: string
  step: DiagnosisStep | null
  evidence: Required<Omit<Schemas["DiagnosisEvidence"], "checks">> & {
    checks: (Omit<Schemas["DiagnosisCheck"], "expected" | "actual"> & {
      expected: JsonValue
      actual: JsonValue
    })[]
  }
  fixes: [Fix, ...Fix[]]
}
