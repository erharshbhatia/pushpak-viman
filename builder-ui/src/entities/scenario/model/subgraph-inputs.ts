/**
 * The inputs form of a subgraph target, typed from its `interface.inputs`, turned into JSON values
 * the harness accepts (strings, numbers, booleans, enums, lists, maps).
 */
import { asObject, parseJson, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The control an input field gets, by its declared type. */
export type InputWidget =
  | { kind: "text"; hint: string }
  | { kind: "number"; integer: boolean }
  | { kind: "bool" }
  | { kind: "enum"; values: string[] }
  | { kind: "json"; hint: string }

/** One field of a subgraph's inputs form. */
export interface InputField {
  name: string
  type: string
  required: boolean
  widget: InputWidget
}

/** A widget per declared type: scalars get their own control, lists, maps and named types JSON. */
export function widgetFor(type: string): InputWidget {
  const t = type.trim()
  const enumMatch = /^enum\[([^\]]*)\]$/.exec(t)

  if (enumMatch) {
    const values = (enumMatch[1] ?? "").split(",").flatMap((v) => {
      const value = v.trim()

      return value ? [value] : []
    })

    return { kind: "enum", values }
  }

  switch (t) {
    case "string":
      return { kind: "text", hint: "text" }
    case "date":
      return { kind: "text", hint: "YYYY-MM-DD" }
    case "datetime":
      return { kind: "text", hint: "YYYY-MM-DDTHH:MM:SSZ" }
    case "duration":
      return { kind: "text", hint: "15m, 2h, 1d" }
    case "int":
      return { kind: "number", integer: true }
    case "decimal":
      return { kind: "number", integer: false }
    case "bool":
      return { kind: "bool" }
    default:
      return {
        kind: "json",
        hint: t.startsWith("list<")
          ? 'a JSON list, e.g. ["a", "b"]'
          : 'a JSON object, e.g. {"field": "value"}',
      }
  }
}

/** The fields of a subgraph's `interface.inputs` (`required` defaults to true, as in the engine). */
export function inputFields(spec: JsonObject): InputField[] {
  const inputs = asObject(asObject(spec.interface).inputs)

  return Object.entries(inputs).map(([name, raw]) => {
    const field = asObject(raw)
    const type = typeof field.type === "string" ? field.type : "string"

    return { name, type, required: field.required !== false, widget: widgetFor(type) }
  })
}

/** What the author typed per input: text for every widget except `bool`. */
export type InputValues = Record<string, string | boolean>

/** The inputs as JSON, or the error of each field that did not read. */
export type InputsResult =
  | { ok: true; inputs: Record<string, JsonValue> }
  | { ok: false; errors: Record<string, string> }

/**
 * The typed form values as the JSON the API takes. An empty optional field is left out; a
 * required one, a number that does not read, an unknown enum value or JSON that does not parse
 * is an error named per field. The engine checks the types again (`NOT_PREVIEWABLE`).
 */
export function readInputs(fields: readonly InputField[], values: InputValues): InputsResult {
  const inputs: Record<string, JsonValue> = {}
  const errors: Record<string, string> = {}

  for (const field of fields) {
    const raw = values[field.name]
    const { widget } = field

    if (widget.kind === "bool") {
      if (raw !== undefined) inputs[field.name] = raw === true
      else if (field.required) inputs[field.name] = false

      continue
    }

    const text = typeof raw === "string" ? raw.trim() : ""

    if (!text) {
      if (field.required) errors[field.name] = "Required."

      continue
    }

    if (widget.kind === "number") {
      const n = Number(text)

      if (!Number.isFinite(n) || (widget.integer && !Number.isInteger(n))) {
        errors[field.name] = widget.integer ? "A whole number." : "A number."
        continue
      }

      // Decimals go as text so no digits are lost on the way (the engine reads both).
      inputs[field.name] = widget.integer ? n : text
    } else if (widget.kind === "enum") {
      if (!widget.values.includes(text)) errors[field.name] = `One of ${widget.values.join(", ")}.`
      else inputs[field.name] = text
    } else if (widget.kind === "json") {
      try {
        inputs[field.name] = parseJson(text)
      } catch {
        errors[field.name] = `Not JSON: ${widget.hint}.`
      }
    } else inputs[field.name] = text
  }

  return Object.keys(errors).length > 0 ? { ok: false, errors } : { ok: true, inputs }
}
