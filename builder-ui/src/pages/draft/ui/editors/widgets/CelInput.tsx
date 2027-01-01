import { useMemo, useRef, useState } from "react"
/**
 * A CEL expression input (graph-format §5): live check against the working document
 * (`POST /validate/expression`, debounced, inline errors), suggestions for what the expression
 * may read (the data picker: ctx slots and their fields, params, input, built-ins, node-local
 * names) and for functions (`GET /catalog/functions`), and a function reference.
 */

import { dataScope, LOCAL_NAMES, tokenAt, PlainDiagnostic } from "@/entities/flow"
import { lookup } from "@/shared/lib/guards"
import { unreachable } from "@/shared/lib/unreachable"
import { Button } from "@/shared/ui/button"
import { Textarea } from "@/shared/ui/textarea"

import { useEditorEnv } from "../../../model/editors/env"
import { useLiveCheck, type CheckState } from "../env"

const MAX_SUGGESTIONS = 8
const NO_LOCALS: readonly string[] = []

/** A CEL field's text, where it sits in the node and its node-local names. */
export interface CelInputProps {
  id: string
  value: string
  onChange: (text: string) => void
  /** Where the expression sits (`nodes.<id>.guard`): checks report against it. */
  yamlPath: string
  locals?: readonly string[]
  placeholder?: string
  /** Skip the live check (e.g. a literal number in a CEL field). */
  noCheck?: boolean
  testId?: string
}

interface Suggestion {
  insert: string
  label: string
  detail: string
}

/** A CEL input with suggestions, a function reference and a live check. */
export function CelInput({
  id,
  value,
  onChange,
  yamlPath,
  locals = NO_LOCALS,
  placeholder,
  noCheck,
  testId,
}: CelInputProps) {
  const env = useEditorEnv()
  const input = useRef<HTMLTextAreaElement>(null)
  const [focused, setFocused] = useState(false)
  const [cursor, setCursor] = useState(0)
  const [showFunctions, setShowFunctions] = useState(false)
  const localKey = locals.join(",")
  const scope = useMemo(
    () =>
      dataScope({
        spec: env.spec,
        namedTypes: env.catalog.types,
        locals: localKey ? localKey.split(",") : [],
      }),
    [env.spec, env.catalog.types, localKey],
  )

  const checkKey =
    noCheck || value.trim() === "" ? null : `${yamlPath}\u0000${localKey}\u0000${value}`
  const check = useLiveCheck(checkKey, () =>
    env.checkExpression({ source: value, yamlPath, locals }),
  )

  const { token } = tokenAt(value, cursor)
  const suggestions = useMemo((): Suggestion[] => {
    if (!focused || token.length === 0) return []

    const data = scope.flatMap((s) =>
      s.path.startsWith(token) && s.path !== token
        ? [
            {
              insert: s.path,
              label: s.path,
              detail:
                s.origin === "local"
                  ? (lookup(LOCAL_NAMES, s.path) ?? "local")
                  : (s.type ?? s.origin),
            },
          ]
        : [],
    )
    const functions = env.catalog.functions.flatMap((f) =>
      f.name.startsWith(token)
        ? [
            {
              insert: `${f.name}(`,
              label: `${f.name}(${arity(f.arity)})`,
              detail: f.doc || "function",
            },
          ]
        : [],
    )

    return [...data, ...functions].slice(0, MAX_SUGGESTIONS)
  }, [focused, token, scope, env.catalog.functions])

  const apply = (s: Suggestion) => {
    const { start } = tokenAt(value, cursor)
    const next = value.slice(0, start) + s.insert + value.slice(cursor)

    onChange(next)
    const at = start + s.insert.length

    requestAnimationFrame(() => {
      input.current?.focus()
      input.current?.setSelectionRange(at, at)
      setCursor(at)
    })
  }

  return (
    <div className="cel-input">
      <div className="cel-row">
        <Textarea
          ref={input}
          id={id}
          className="cel min-h-0 resize-y font-mono text-xs font-regular"
          rows={Math.min(
            8,
            Math.max(
              1,
              value.split("\n").reduce((n, l) => n + Math.max(1, Math.ceil(l.length / 48)), 0),
            ),
          )}
          value={value}
          placeholder={placeholder ?? "condition, e.g. ctx.amount > 0"}
          spellCheck={false}
          data-testid={testId}
          onChange={(e) => {
            onChange(e.target.value)
            setCursor(e.target.selectionStart)
          }}
          onSelect={(e) => setCursor(e.currentTarget.selectionStart)}
          onFocus={() => setFocused(true)}
          onBlur={() => setTimeout(() => setFocused(false), 150)}
        />
        <Button
          variant="ghost"
          size="icon-sm"
          className="font-mono text-sm"
          title="CEL functions"
          aria-label="CEL functions"
          aria-expanded={showFunctions}
          onClick={() => setShowFunctions((v) => !v)}
        >
          ƒ
        </Button>
      </div>
      {suggestions.length > 0 && (
        <ul className="suggestions" aria-label="Suggestions">
          {suggestions.map((s) => (
            <li key={s.label}>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => apply(s)}
              >
                <code>{s.label}</code> <span className="text-text-tertiary">{s.detail}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <CheckLine state={check} testId={testId ? `check-${testId}` : undefined} source={value} />
      {showFunctions && (
        <FunctionHelp onPick={(name) => apply({ insert: `${name}(`, label: name, detail: "" })} />
      )}
    </div>
  )
}

function arity(n: number): string {
  return Array.from({ length: n }, (_, i) => String.fromCharCode(97 + i)).join(", ")
}

/**
 * The result of a live check, inline under the input: findings in plain words first, code
 * second. The tick says "syntax OK", not "valid": the check compiles and resolves
 * names, it does not prove the expression does what was meant.
 */
export function CheckLine({
  state,
  testId,
  source,
  quiet,
}: {
  state: CheckState
  testId?: string | undefined
  source?: string | null
  /** The formula is not on screen: say nothing when it is fine, only what is wrong. */
  quiet?: boolean
}) {
  switch (state.status) {
    case "idle":
      return null
    case "checking":
      return (
        <div
          className="text-xs leading-xs text-text-tertiary"
          data-testid={testId}
          data-check="checking"
        >
          checking…
        </div>
      )
    case "ok":
      // Still in the page for the tests and readers of `data-check`, but nothing to read.
      if (quiet && state.diagnostics.length === 0)
        return <div hidden data-testid={testId} data-check="ok" />

      return (
        <div className="text-xs leading-xs text-success-text" data-testid={testId} data-check="ok">
          {quiet ? "" : "✓ syntax OK"}
          {state.diagnostics.map((d) => (
            <span key={`${d.code}:${d.yaml_path}:${d.message}`} className="warn">
              {" "}
              · <PlainDiagnostic d={d} source={source ?? null} />
            </span>
          ))}
        </div>
      )
    case "invalid":
      return (
        <ul
          className="text-xs leading-xs text-danger-text"
          data-testid={testId}
          data-check="invalid"
        >
          {state.diagnostics.map((d) => (
            <li key={`${d.code}:${d.yaml_path}:${d.message}`}>
              <PlainDiagnostic d={d} source={source ?? null} />
            </li>
          ))}
        </ul>
      )
    case "unavailable":
      return (
        <div
          className="text-xs leading-xs text-text-tertiary"
          data-testid={testId}
          data-check="unavailable"
        >
          could not check: {state.message}
        </div>
      )
    default:
      return unreachable(state)
  }
}

function FunctionHelp({ onPick }: { onPick: (name: string) => void }) {
  const env = useEditorEnv()

  return (
    <section className="function-help" aria-label="CEL functions">
      <p className="text-text-tertiary">
        Standard CEL (<code>size</code>, <code>has</code>, <code>exists</code>, <code>all</code>,{" "}
        <code>map</code>, <code>filter</code>, operators) plus these engine and connector functions:
      </p>
      <ul>
        {env.catalog.functions.map((f) => (
          <li key={f.name}>
            <Button variant="link" size="sm" onClick={() => onPick(f.name)}>
              <code>
                {f.name}({arity(f.arity)})
              </code>
            </Button>{" "}
            <span className="text-text-tertiary">
              {f.doc}
              {f.may_return_unknown ? " (may be UNKNOWN)" : ""}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
