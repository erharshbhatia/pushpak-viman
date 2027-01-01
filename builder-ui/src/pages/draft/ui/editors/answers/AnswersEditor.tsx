/**
 * "Answers" on a CHOOSE: one box per answer the author types,
 * "+ Add answer", and a language switch for the labels. An answer is stored when its box is
 * left (or Enter is pressed): its value is generated from the label then and never shown or
 * changed again, so routes and saved answers keep working when the label is reworded. The
 * labels go to the generated `choice_labels` template (`answers.ts`); a removed answer's own
 * exit (`choice.<value>`) goes with it.
 */
import { XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { cn } from "@/shared/lib/cn"
import { canonical, type JsonObject } from "@/shared/lib/json"
import { languageTabs } from "@/shared/lib/languages"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

import {
  answerId,
  DEFAULT_LANGUAGE,
  pruneAnswerExits,
  readAnswers,
  writeAnswers,
  type Answer,
} from "../../../model/editors/answers/answers"
import { useTranslateLabels } from "../../../model/editors/answers/translate-labels"
import type { WriteOptions } from "../../../model/editors/autofill/use-auto-save"
import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import type { EdgeAccess } from "../../../model/editors/types"

interface Row {
  key: number
  id: string | null
  label: string
}

let lastKey = 0
const nextKey = () => ++lastKey

/** The answers as boxes; a question with none starts with one empty box to type in. */
function rowsOf(answers: readonly Answer[]): Row[] {
  const rows = answers.map((a) => ({ key: nextKey(), id: a.id, label: a.label }))

  return rows.length > 0 ? rows : [{ key: nextKey(), id: null, label: "" }]
}

/** The typed answers of a question, with their labels in each language. */
export function AnswersEditor({
  nodeId,
  config,
  write,
  edges,
}: {
  nodeId: string
  config: JsonObject
  write: (config: JsonObject, options?: WriteOptions) => void
  edges?: EdgeAccess | undefined
}) {
  const env = useEditorEnv()
  const stored = readAnswers({ config, spec: env.spec })
  const source = canonical({ a: stored.answers, t: stored.translations })
  const [state, setState] = useState(() => ({ rows: rowsOf(stored.answers), source }))
  const [language, setLanguage] = useState(DEFAULT_LANGUAGE)
  const translate = useTranslateLabels()
  // The box "+ Add answer" made takes the focus (the first one does not: the question does).
  const [added, setAdded] = useState<number | null>(null)
  const focusAdded = (box: HTMLInputElement | null) => {
    if (!box) return

    box.focus()
    setAdded(null)
  }

  if (state.source !== source) {
    // Stored answers changed elsewhere (undo, another panel): keep unsaved boxes, re-read the rest.
    const drafts = state.rows.filter((r) => r.id === null)
    const rows = stored.answers.map((a) => ({ key: nextKey(), id: a.id, label: a.label }))

    setState({ rows: rows.length + drafts.length > 0 ? [...rows, ...drafts] : rowsOf([]), source })
  }

  const rows = state.rows

  const commit = (next: Row[], translations = stored.translations) => {
    const taken: string[] = []
    const answers: Answer[] = []
    const kept: Row[] = []

    for (const row of next) {
      const label = row.label.trim()

      if (label === "") {
        if (row.id === null) kept.push(row)

        continue
      }

      const id = row.id ?? answerId(label, [...taken, ...next.flatMap((r) => (r.id ? [r.id] : []))])

      taken.push(id)
      answers.push({ id, label })
      kept.push({ ...row, id, label })
    }

    const nextSource = canonical({ a: answers, t: translations })

    setState({ rows: kept, source: nextSource })

    if (nextSource === source) return

    const result = writeAnswers({ config, spec: env.spec, nodeId, answers, translations })

    write(result.config, {
      refresh: true,
      spec: (spec) => ({
        ...spec,
        responses: writeAnswers({ config, spec, nodeId, answers, translations }).responses,
      }),
    })

    if (edges) {
      const pruned = pruneAnswerExits(
        edges.labels,
        answers.map((a) => a.id),
      )

      if (pruned) edges.onEdges(pruned)
    }
  }

  const setLabel = (key: number, label: string) =>
    setState((s) => ({ ...s, rows: s.rows.map((r) => (r.key === key ? { ...r, label } : r)) }))
  const tabs = languageTabs(Object.keys(stored.translations))
  const translating = language !== DEFAULT_LANGUAGE

  return (
    <div className="answers flex flex-col gap-2" data-testid="answers">
      <div className="field-head">
        <span className="field-label">Answers</span>
      </div>
      <div className={look.listCard}>
        <span className={look.tabStrip}>
          <ToggleGroup
            variant="segmented"
            aria-label="Answers: language"
            value={[language]}
            onValueChange={(next) => {
              const picked = tabs.find((t) => next.includes(t.code))

              if (picked) setLanguage(picked.code)
            }}
          >
            {tabs.map((tab) => (
              <ToggleGroupItem
                key={tab.code}
                value={tab.code}
                data-testid={`answers-lang-${tab.code}`}
              >
                {tab.name}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <Button
            variant="ghost"
            size="sm"
            className="ml-auto text-primary hover:text-primary"
            disabled={translate.busy || stored.answers.length === 0}
            title="Drafts the empty languages from the English answers, for you to review before saving"
            data-testid="answers-translate"
            onClick={() =>
              void translate.run({
                set: {
                  english: Object.fromEntries(stored.answers.map((a) => [a.id, a.label])),
                  written: stored.translations,
                },
                languages: tabs.map((t) => t.code),
                apply: (drafts) => {
                  const merged = { ...stored.translations }

                  for (const [code, byId] of Object.entries(drafts))
                    merged[code] = { ...merged[code], ...byId }

                  commit(rows, merged)
                  const first = Object.keys(drafts)[0]

                  if (first) setLanguage(first)
                },
              })
            }
          >
            {translate.busy ? "Translating…" : "Translate"}
          </Button>
        </span>
        {translate.note && (
          <output
            className={cn(
              "block border-b border-border px-2.75 py-1.5 text-xs leading-xs",
              translate.note.ok ? "text-text-tertiary" : "bg-warning-bg text-warning-text",
            )}
            data-testid="answers-translate-note"
          >
            {translate.note.text}
          </output>
        )}
        <ol className="m-0 flex list-none flex-col p-0">
          {rows.map((row, index) => (
            <li key={row.key} className={look.listRow} data-testid={`answer-${index}`}>
              <span aria-hidden="true" className="w-4 shrink-0 text-xs text-text-tertiary">
                {index + 1}
              </span>
              {translating ? (
                <Input
                  className="min-w-0 flex-1 font-regular"
                  aria-label={`Answer ${index + 1} in ${language}`}
                  value={row.id ? (stored.translations[language]?.[row.id] ?? "") : ""}
                  placeholder={row.label}
                  disabled={row.id === null}
                  data-testid={`answer-${index}-label`}
                  onChange={(e) => {
                    if (!row.id) return

                    const forLanguage = {
                      ...stored.translations[language],
                      [row.id]: e.target.value,
                    }

                    commit(rows, { ...stored.translations, [language]: forLanguage })
                  }}
                />
              ) : (
                <Input
                  className="min-w-0 flex-1 font-regular"
                  aria-label={`Answer ${index + 1}`}
                  value={row.label}
                  placeholder="What the customer can pick, e.g. No power"
                  data-testid={`answer-${index}-label`}
                  ref={row.key === added ? focusAdded : undefined}
                  onChange={(e) => setLabel(row.key, e.target.value)}
                  onBlur={() => commit(rows)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") commit(rows)
                  }}
                />
              )}
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Remove answer ${index + 1}`}
                data-testid={`answer-${index}-remove`}
                onClick={() => commit(rows.filter((r) => r.key !== row.key))}
              >
                <XIcon aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ol>
        {!translating && (
          <div className="px-1.5 py-1.5">
            <Button
              variant="ghost"
              size="sm"
              className="w-fit"
              data-testid="answer-add"
              onClick={() => {
                const key = nextKey()

                setAdded(key)
                setState((s) => ({ ...s, rows: [...s.rows, { key, id: null, label: "" }] }))
              }}
            >
              + Add answer
            </Button>
          </div>
        )}
      </div>
      {!stored.generated && stored.answers.length > 0 && (
        <div className={look.hint} data-testid="answers-custom-labels">
          The button texts come from a message written by hand; editing the answers here replaces
          it.
        </div>
      )}
    </div>
  )
}
