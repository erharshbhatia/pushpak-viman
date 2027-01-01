/**
 * Undo and redo over the canvas's working copy: a bounded stack of states,
 * each with a key (the canonical document it shows). Recording a state equal to the current one
 * does nothing, so selection, styling and other non-edits never fill the stack; recording after
 * an undo drops the redo branch. Pure; the canvas records a state after each settled edit and
 * restores the state `undo`/`redo` return.
 *
 * An automatic follow-up the canvas makes by itself (moving apart cards an edit made overlap) is
 * not an edit of its own: `amend` folds it into the current state, so one undo takes back the
 * author's move and its follow-up together (a card move used to need two
 * undos, and the first one only undid the follow-up's few pixels).
 */
import { defined } from "@/shared/lib/defined"

/** A bounded undo stack of states, each with the key it is compared by. */
export interface History<T> {
  /** Past states, oldest first; the last one is the current state. */
  readonly past: readonly { key: string; state: T }[]
  /** States undone, the next redo last. */
  readonly future: readonly { key: string; state: T }[]
  /** The most past states kept; the oldest go first. */
  readonly limit: number
}

/** How many states a history keeps by default. */
export const HISTORY_LIMIT = 100

interface StartHistoryInput<T> {
  key: string
  state: T
  limit?: number
}

/** A history whose only state is `state` (key `key`). */
export function startHistory<T>({
  key,
  state,
  limit = HISTORY_LIMIT,
}: StartHistoryInput<T>): History<T> {
  return { past: [{ key, state }], future: [], limit }
}

/** The current state's key, or null for an empty history. */
export function currentKey<T>(history: History<T>): string | null {
  return history.past.at(-1)?.key ?? null
}

interface RecordInput<T> {
  history: History<T>
  key: string
  state: T
}

/** Record `state` as the new current state (a no-op when its key is the current key). */
export function record<T>({ history, key, state }: RecordInput<T>): History<T> {
  if (currentKey(history) === key) return history

  const past = [...history.past, { key, state }]

  return { ...history, past: past.slice(Math.max(0, past.length - history.limit)), future: [] }
}

interface AmendInput<T> {
  history: History<T>
  key: string
  state: T
}

/**
 * Replace the current state with `state` (key `key`) without adding a step and without dropping
 * the redo branch: for adjustments the canvas makes by itself after an edit or a restore.
 */
export function amend<T>({ history, key, state }: AmendInput<T>): History<T> {
  if (history.past.length === 0) return { ...history, past: [{ key, state }] }

  if (currentKey(history) === key) return history

  return { ...history, past: [...history.past.slice(0, -1), { key, state }] }
}

/** Whether there is a state before the current one. */
export function canUndo<T>(history: History<T>): boolean {
  return history.past.length > 1
}

/** Whether an undone state can be put back. */
export function canRedo<T>(history: History<T>): boolean {
  return history.future.length > 0
}

/** Step back: the new history and the state to restore, or null when there is nothing to undo. */
export function undo<T>(history: History<T>): { history: History<T>; state: T } | null {
  if (!canUndo(history)) return null

  const current = defined(history.past.at(-1), "history.past.at(-1)")
  const past = history.past.slice(0, -1)

  return {
    history: { ...history, past, future: [...history.future, current] },
    state: defined(past.at(-1), "past.at(-1)").state,
  }
}

/** Step forward again: the new history and the state to restore, or null. */
export function redo<T>(history: History<T>): { history: History<T>; state: T } | null {
  const next = history.future.at(-1)

  if (!next) return null

  return {
    history: { ...history, past: [...history.past, next], future: history.future.slice(0, -1) },
    state: next.state,
  }
}
