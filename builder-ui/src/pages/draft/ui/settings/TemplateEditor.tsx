/**
 * One message template (graph-format §8). Authors see words with customer details as chips and
 * an "Insert detail" menu: the Jinja template is written
 * underneath and never typed. Developers (Settings → Advanced) can switch one box to its
 * template text, with the live check against the engine's sandbox (`POST /validate/template`,
 * judged in the scope of the unsaved document) and completion of filters, `ctx.*` slots and
 * `params.*`.
 */
import { useCallback, useMemo, useRef, useState } from "react"

import {
  useFieldCheck,
  chipLabel,
  insertableDetails,
  isDeclared,
  newSlotName,
  type DetailType,
  detailSource,
  type TemplatePart,
} from "@/entities/flow"
import { DetailText, type DetailTextHandle } from "@/pages/draft/ui/details/DetailText"
import { InsertMenu } from "@/pages/draft/ui/details/InsertMenu"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Textarea } from "@/shared/ui/textarea"

import {
  applyCompletion,
  templateCompletions,
  type Completion,
  type TemplateScope,
} from "../../model/settings/template-completions"
import { CheckVerdict } from "./widgets"

import "@/pages/draft/ui/details/details.css"

const NO_LOCALS: readonly string[] = []

/** One message template: words with detail chips, or (for developers) its template text. */
export function TemplateEditor({
  value,
  onChange,
  document,
  yamlPath,
  scope,
  testId,
  hideCheck = false,
  ariaLabel,
  placeholder,
  locals = NO_LOCALS,
  onRemember,
  allowSource = false,
  onFocusChange,
  unfilled,
}: {
  value: string
  onChange: (text: string) => void
  document: JsonObject
  yamlPath: string
  scope: TemplateScope
  testId?: string
  /** The host shows its own check (a node's inline message, checked with its locals). */
  hideCheck?: boolean
  /** Names the box ("What the bot asks"). */
  ariaLabel?: string
  placeholder?: string
  /** Names the template may read besides the document's (`item` for per-item labels). */
  locals?: readonly string[]
  /** Declare a new detail (a context slot) named by the author; returns the slot. Absent: not offered. */
  onRemember?: (name: string, slot: string) => void
  /** Offer "Template text" (developers, Settings → Advanced). */
  allowSource?: boolean
  onFocusChange?: (focused: boolean) => void
  /** Slots no step before this message fills: their chips are drawn as warnings. */
  unfilled?: ReadonlySet<string>
}) {
  const [source, setSource] = useState(false)
  const box = useRef<DetailTextHandle>(null)
  const types: readonly DetailType[] = useMemo(() => scope.types ?? [], [scope.types])
  const items = useMemo(
    () =>
      insertableDetails({
        spec: document,
        types,
        options: {
          locals,
          filters: scope.filters.length > 0 ? scope.filters : undefined,
        },
      }),
    [document, types, locals, scope.filters],
  )
  const label = useCallback(
    (part: TemplatePart) => chipLabel({ part, spec: document, types }),
    [document, types],
  )
  const missing = useCallback(
    (part: TemplatePart) => {
      const path = part.kind === "tag" || part.kind === "text" ? null : part.path

      if (path === null || locals.includes(path.split(".")[0] ?? "")) return false

      const [root, slot] = path.split(".")

      return (
        !isDeclared(path, document) ||
        (root === "ctx" && slot !== undefined && (unfilled?.has(slot) ?? false))
      )
    },
    [document, locals, unfilled],
  )
  const remember = onRemember
    ? (name: string) => {
        const slot = newSlotName(name, document)

        onRemember(name, slot)

        return detailSource({ path: `ctx.${slot}` })
      }
    : undefined

  return (
    <div className="template-editor" data-testid={testId}>
      {source ? (
        <SourceEditor
          value={value}
          onChange={onChange}
          document={document}
          yamlPath={yamlPath}
          scope={scope}
          hideCheck={hideCheck}
        />
      ) : (
        <DetailText
          ref={box}
          value={value}
          onChange={onChange}
          label={label}
          missing={missing}
          ariaLabel={ariaLabel ?? "Message"}
          placeholder={placeholder || undefined}
          testId={testId ? `${testId}-text` : undefined}
          onFocusChange={onFocusChange}
        />
      )}
      <div className="template-footer">
        {!source && (
          <InsertMenu
            items={items}
            onInsert={(s) => box.current?.insert(s)}
            onRemember={remember}
          />
        )}
        {allowSource && (
          <Button
            variant="link"
            size="sm"
            data-testid={testId ? `${testId}-source` : "template-source"}
            onClick={() => setSource((shown) => !shown)}
          >
            {source ? "Show as words and details" : "Template text"}
          </Button>
        )}
      </div>
    </div>
  )
}

/** The template text, for developers: completion, and the engine's live check. */
function SourceEditor({
  value,
  onChange,
  document,
  yamlPath,
  scope,
  hideCheck,
}: {
  value: string
  onChange: (text: string) => void
  document: JsonObject
  yamlPath: string
  scope: TemplateScope
  hideCheck: boolean
}) {
  const area = useRef<HTMLTextAreaElement>(null)
  const [caret, setCaret] = useState<number | null>(null)
  const check = useFieldCheck({ kind: "template", source: value, document, yamlPath })
  const suggestions =
    caret === null ? [] : templateCompletions({ text: value, caret, scope }).slice(0, 8)

  const apply = (completion: Completion) => {
    const at = caret ?? value.length
    const next = applyCompletion({ text: value, caret: at, completion })

    onChange(next.text)
    setCaret(next.caret)
    requestAnimationFrame(() => {
      area.current?.focus()
      area.current?.setSelectionRange(next.caret, next.caret)
    })
  }

  return (
    <>
      <Textarea
        className="min-h-0 font-mono text-sm font-regular"
        ref={area}
        aria-label={`template ${yamlPath}`}
        rows={Math.min(8, Math.max(2, Math.ceil(value.length / 90)))}
        value={value}
        onChange={(e) => {
          onChange(e.target.value)
          setCaret(e.target.selectionStart)
        }}
        onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
        onBlur={() => setTimeout(() => setCaret(null), 150)}
        onKeyDown={(e) => {
          if (e.key === "Tab" && suggestions[0]) {
            e.preventDefault()
            apply(suggestions[0])
          }
        }}
      />
      {suggestions.length > 0 && (
        <ul className="template-suggestions" aria-label="suggestions">
          {suggestions.map((s) => (
            <li key={`${s.kind}:${s.insert}`}>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => apply(s)}
              >
                <span className="text-text-tertiary">{s.kind}</span> {s.insert}
              </button>
            </li>
          ))}
        </ul>
      )}
      {!hideCheck && (
        <CheckVerdict check={check.data} pending={check.isFetching} testId="template-check" />
      )}
      {!hideCheck && check.isError && (
        <span className="settings-error">the check could not run</span>
      )}
    </>
  )
}
