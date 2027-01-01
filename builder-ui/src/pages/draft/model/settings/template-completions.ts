/**
 * Autocomplete for response templates (graph-format §8: Jinja in a restricted sandbox, reading
 * `ctx.*`, `params.*` and the catalog's filters). Given the text before the caret, what could
 * come next: a filter after `|`, a context slot after `ctx.`, a param after `params.`, and a
 * field of a typed slot after `ctx.<slot>.` (from local and catalog types). Pure.
 */
import { dataScope, type NamedTypeFields } from "@/entities/flow"
import type { DetailType } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

/** What a template can read: filters, context slots, params and typed paths. */
export interface TemplateScope {
  filters: readonly string[]
  ctx: readonly string[]
  params: readonly string[]
  /** Every readable path with its fields expanded (`ctx.order.status`), for field completion. */
  paths?: readonly string[]
  /** Catalog types with field titles and value labels: the friendly names of details. */
  types?: readonly DetailType[]
}

/** The `ctx.*` paths of `spec` with the fields of their types expanded (local and catalog types). */
export function templatePaths(spec: JsonObject, namedTypes: readonly NamedTypeFields[]): string[] {
  return dataScope({ spec, namedTypes }).flatMap((entry) =>
    entry.origin === "context" ? [entry.path] : [],
  )
}

/** One suggestion for the word before the caret. */
export interface Completion {
  /** What replaces the partial word before the caret. */
  insert: string
  /** How many characters before the caret it replaces. */
  replace: number
  kind: "filter" | "ctx" | "param" | "field"
}

const FILTER_AFTER = /\|\s*([a-z_]*)$/
const FIELD_AFTER = /\b(ctx(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\.([A-Za-z_][A-Za-z0-9_]*)?$/
const CTX_AFTER = /\bctx\.([A-Za-z_]*)$/
const PARAM_AFTER = /\bparams\.([A-Za-z_]*)$/

/** Only inside a `{{ ... }}` or `{% ... %}` block is anything completed. */
function insideBlock(before: string): boolean {
  const open = Math.max(before.lastIndexOf("{{"), before.lastIndexOf("{%"))
  const close = Math.max(before.lastIndexOf("}}"), before.lastIndexOf("%}"))

  return open >= 0 && open > close
}

interface TemplateCompletionsInput {
  text: string
  caret: number
  scope: TemplateScope
}

/** The completions for the text before `caret`, inside a template block only. */
export function templateCompletions({
  text,
  caret,
  scope,
}: TemplateCompletionsInput): Completion[] {
  const before = text.slice(0, caret)

  if (!insideBlock(before)) return []

  const filter = FILTER_AFTER.exec(before)

  if (filter) return pick({ names: scope.filters, partial: filter[1] ?? "", kind: "filter" })

  const field = FIELD_AFTER.exec(before)

  if (field && scope.paths) {
    const parent = `${field[1] ?? ""}.`
    const fields = scope.paths.flatMap((p) => {
      const rest = p.slice(parent.length)

      return p.startsWith(parent) && !rest.includes(".") ? [rest] : []
    })

    return pick({ names: fields, partial: field[2] ?? "", kind: "field" })
  }

  const ctx = CTX_AFTER.exec(before)

  if (ctx) return pick({ names: scope.ctx, partial: ctx[1] ?? "", kind: "ctx" })

  const param = PARAM_AFTER.exec(before)

  if (param) return pick({ names: scope.params, partial: param[1] ?? "", kind: "param" })

  return []
}

interface PickInput {
  names: readonly string[]
  partial: string
  kind: Completion["kind"]
}

function pick({ names, partial, kind }: PickInput): Completion[] {
  return names.flatMap((name) =>
    name.startsWith(partial) && name !== partial
      ? [{ insert: name, replace: partial.length, kind }]
      : [],
  )
}

interface ApplyCompletionInput {
  text: string
  caret: number
  completion: Completion
}

/** `text` with `completion` applied at `caret`; returns the new text and caret. */
export function applyCompletion({ text, caret, completion }: ApplyCompletionInput): {
  text: string
  caret: number
} {
  const start = caret - completion.replace

  return {
    text: text.slice(0, start) + completion.insert + text.slice(caret),
    caret: start + completion.insert.length,
  }
}
