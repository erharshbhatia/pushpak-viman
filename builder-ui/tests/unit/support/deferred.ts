function notCreated(): never {
  throw new Error("The promise has not been created")
}

/** A promise a test completes after a competing operation, without changing production timing. */
export function deferred<T>() {
  let resolve: (value: T) => void = notCreated
  const promise = new Promise<T>((complete) => {
    resolve = complete
  })

  return { promise, resolve }
}
