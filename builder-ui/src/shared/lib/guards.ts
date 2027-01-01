/** Type guards for small local checks; data from outside goes through a parser built on these. */

/** A non-null, non-array object, narrowed so its keys can be read. */
export function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

export function isArray(value: unknown): value is unknown[] {
  return Array.isArray(value)
}

/** `value[key]` for an array's index or an object's own key; `undefined` for anything else. */
export function childAt(value: unknown, key: string): unknown {
  if (isArray(value)) return value[Number(key)]

  return isObject(value) ? lookup(value, key) : undefined
}

export function isString(value: unknown): value is string {
  return typeof value === "string"
}

/** A number other than NaN. */
export function isNumber(value: unknown): value is number {
  return typeof value === "number" && !Number.isNaN(value)
}

export function isBoolean(value: unknown): value is boolean {
  return typeof value === "boolean"
}

export function isElement(value: unknown): value is Element {
  return value instanceof Element
}

/** Is `value` one of `choices`? Narrows a control's string value to its union. */
export function isOneOf<const T extends string>(choices: readonly T[], value: unknown): value is T {
  return choices.some((choice) => choice === value)
}

/** Is `key` one of `table`'s own keys? Narrows a raw string to the table's key type. */
export function isKeyOf<T extends object>(table: T, key: string): key is Extract<keyof T, string> {
  return Object.hasOwn(table, key)
}

/** `table[key]` for a raw string key: `undefined` unless the table owns the key (never an inherited one like `constructor`). */
export function lookup<T extends object>(
  table: T,
  key: string,
): T[Extract<keyof T, string>] | undefined {
  return isKeyOf(table, key) ? table[key] : undefined
}
