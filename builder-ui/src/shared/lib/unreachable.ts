/**
 * Ends an exhaustive `switch`: the call only compiles while every case is handled, and throws
 * if a value from outside the types ever gets there.
 */
export function unreachable(value: never): never {
  throw new Error(`Unhandled value: ${JSON.stringify(value)}`)
}
