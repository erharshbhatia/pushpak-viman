/**
 * Which lines the canvas draws. A line it does not draw is a chip on
 * its source's exit ("→ Hand to a person", "↺ back to Wait for update"); every edge stays in the
 * canvas state (and is saved). What is drawn is the forward flow from the entry, top to bottom,
 * around its main path (`spine.ts`):
 *
 * - **Endings** (`hubs`): every finish, failure and hand-off, and every reply whose only way on
 *   is an ending ("Reply: I can't start a restart"). Each sits once in the endings lane; every
 *   line into one, and every line out of one, is a chip. No long lines into shared endings.
 * - **Loops** (`loop`): a true back edge. A depth-first walk from the
 *   entry, taking each node's exits in their stored (business) order, finds an edge whose target
 *   is still on the walk's path. A jump forward or across is not a loop. Parts the entry never
 *   reaches (an expiry chain, a half-built branch) are walked from their own roots.
 * - **Shared steps** (`shared`): a step reached from more than two places keeps one drawn line
 *   (from the main path when it is on it, else from the first place the walk reaches it from);
 *   the others are chips.
 * - **Jumps** (`jump`, when positions are known): lines only ever go down. A line other than the
 *   main path's whose target sits level with or above its source (a step in the next column of
 *   a wrapped flow, a card moved up) is a chip.
 */
import { type MainPath } from "./spine"

/** Why a line is drawn as a chip instead: an ending, a loop back, a shared step or a jump. */
export type StubKind = "hub" | "loop" | "shared" | "jump"

/** What declutter decided: the endings lane, the lines drawn as chips, and the main path. */
export interface Stubs {
  /** Nodes drawn in the endings lane (every line into or out of them is a chip). */
  hubs: ReadonlySet<string>
  /** Edge id → why it is a chip. */
  edges: ReadonlyMap<string, StubKind>
  /** The main path: drawn as one straight column. */
  spine: MainPath
}
