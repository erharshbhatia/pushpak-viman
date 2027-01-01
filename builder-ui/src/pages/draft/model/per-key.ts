/**
 * One value per key, made the first time the key is asked for and given back the same after:
 * the flow tab's node panel hands an editor the same handlers for
 * a node on every render. Make a new one when what the values close over changes. Pure.
 */

export function perKey<K, V>(make: (key: K) => V): (key: K) => V {
  const made = new Map<K, { value: V }>()

  return (key) => {
    const found = made.get(key)

    if (found) return found.value

    const value = make(key)

    made.set(key, { value })

    return value
  }
}
