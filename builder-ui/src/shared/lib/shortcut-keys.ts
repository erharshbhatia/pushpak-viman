/** Whether this machine is a Mac or an iPhone/iPad, where shortcuts use ⌘ instead of Ctrl. */
const APPLE = /Mac|iPhone|iPad/.test(globalThis.navigator?.userAgent ?? "")

/** A Ctrl/⌘ shortcut as this machine writes it: `⌘S` on a Mac, `Ctrl S` elsewhere. */
export function shortcutKeys(key: string): string {
  return APPLE ? `⌘${key}` : `Ctrl ${key}`
}
