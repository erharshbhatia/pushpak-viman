/**
 * Dev-only hook for the Playwright tests: read canvas state and bring a node into view without
 * driving a canvas's internals through the DOM. The draft tab's flow canvas (`focus`, `nodes`,
 * `edges`, `snapshot`) installs it. Never installed in a production build.
 */
export interface CanvasTestHook {
  focus(nodeId: string): void
  nodes(): unknown[]
  edges(): unknown[]
  snapshot(): unknown
  /** The layout's numbers as drawn now. */
  metrics?(): unknown
  /** Pairs of cards whose measured boxes overlap, `a×b` (always empty). */
  overlaps?(): string[]
  /** The main path's node ids. */
  mainPath?(): string[]
  /** The stages shown, which are collapsed, and the stage cards drawn. */
  stages?(): unknown
}

declare global {
  interface Window {
    __builderCanvas?: CanvasTestHook
  }
}

/** The `window` key the Playwright tests read the hook from (`window.__builderCanvas`). */
const HOOK_KEY = "__builderCanvas"

/** Puts `hook` on `window` in development only; returns the call that takes it off again. */
export function installTestHook(hook: CanvasTestHook): () => void {
  if (!import.meta.env.DEV) return () => undefined

  window[HOOK_KEY] = hook

  return () => {
    if (window[HOOK_KEY] === hook) delete window[HOOK_KEY]
  }
}
