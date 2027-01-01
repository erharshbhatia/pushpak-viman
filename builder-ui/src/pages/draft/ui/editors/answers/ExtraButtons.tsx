/**
 * "Extra buttons" on a CHOOSE, edited like answers: one box
 * per button for what it says ("Main menu"), "+ Add a button", language tabs with Translate. Ids
 * and the response behind each button are generated and never shown; a button is stored only
 * once it has words. Each leaves by its own exit (`option.<id>`), routed in "Where it goes" and
 * drawn as its own dot on the card.
 */
import { XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { cn } from "@/shared/lib/cn"
import { focusOnMount } from "@/shared/lib/focus-on-mount"
import { type JsonObject } from "@/shared/lib/json"
import { languageTabs } from "@/shared/lib/languages"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

import {
  extraId,
  extraResponseId,
  readExtras,
  removeExtra,
  withExtraText,
} from "../../../model/editors/answers/extras"
import { useTranslateLabels } from "../../../model/editors/answers/translate-labels"
import type { WriteOptions } from "../../../model/editors/autofill/use-auto-save"
import { useEditorEnv } from "../../../model/editors/env"
import {
  messageLanguages,
  messageText,
  withMessageText,
} from "../../../model/editors/inline/message"
import * as look from "../../../model/editors/look"
import type { EdgeAccess } from "../../../model/editors/types"

const DEFAULT_LANGUAGE = "en"

/** The extra buttons offered next to a list's choices, with their words per language. */
export function ExtraButtons({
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
  const extras = readExtras({ config, spec: env.spec })
  const [language, setLanguage] = useState(DEFAULT_LANGUAGE)
  const [draft, setDraft] = useState<string | null>(null)
  // Words typed in English, kept until the box is left (a blank one is not stored).
  const [typing, setTyping] = useState<Record<string, string>>({})
  const translate = useTranslateLabels()
  const present = [
    ...new Set(extras.flatMap((e) => (e.label ? messageLanguages(env.spec, e.label) : []))),
  ]
  const tabs = languageTabs(present)
  const translating = language !== DEFAULT_LANGUAGE

  const add = (text: string) => {
    const words = text.trim()

    setDraft(null)

    if (words === "") return

    const id = extraId(words, config)
    const label = extraResponseId({ nodeId, id, spec: env.spec })
    const list = Array.isArray(config.extra_options) ? config.extra_options : []

    write(
      { ...config, extra_options: [...list, { id, label }] },
      {
        spec: (spec) =>
          withMessageText({ spec, responseId: label, language: DEFAULT_LANGUAGE, text: words }),
      },
    )
  }
  const remove = (id: string) => {
    const result = removeExtra({ config, spec: env.spec, nodeId, id, labels: edges?.labels ?? [] })

    write(result.config, {
      spec: (spec) => removeExtra({ config, spec, nodeId, id, labels: [] }).spec,
    })

    if (result.labels && edges) edges.onEdges(result.labels)
  }

  return (
    <div className="answers extra-buttons flex flex-col gap-2" data-testid="extra-buttons">
      <div className="field-head">
        <span className="field-label">Extra buttons</span>
      </div>
      <div className={look.listCard}>
        {extras.length > 0 && (
          <span className={look.tabStrip}>
            <ToggleGroup
              variant="segmented"
              aria-label="Extra buttons: language"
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
                  data-testid={`extra-lang-${tab.code}`}
                >
                  {tab.name}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto text-primary hover:text-primary"
              disabled={translate.busy}
              data-testid="extra-translate"
              onClick={() =>
                void translate.run({
                  set: {
                    english: Object.fromEntries(extras.map((e) => [e.id, e.text])),
                    written: Object.fromEntries(
                      tabs.map((t) => [
                        t.code,
                        Object.fromEntries(
                          extras.map((e) => [
                            e.id,
                            e.label
                              ? messageText({
                                  spec: env.spec,
                                  responseId: e.label,
                                  language: t.code,
                                })
                              : "",
                          ]),
                        ),
                      ]),
                    ),
                  },
                  languages: tabs.map((t) => t.code),
                  apply: (drafts) =>
                    write(config, {
                      spec: (spec) =>
                        Object.entries(drafts).reduce(
                          (next, [code, byId]) =>
                            Object.entries(byId).reduce((acc, [id, words]) => {
                              const extra = extras.find((e) => e.id === id)

                              return extra?.label
                                ? withMessageText({
                                    spec: acc,
                                    responseId: extra.label,
                                    language: code,
                                    text: words,
                                  })
                                : acc
                            }, next),
                          spec,
                        ),
                    }),
                })
              }
            >
              {translate.busy ? "Translating…" : "Translate"}
            </Button>
          </span>
        )}
        {translate.note && (
          <output
            className={cn(
              "block border-b border-border px-2.75 py-1.5 text-xs leading-xs",
              translate.note.ok ? "text-text-tertiary" : "bg-warning-bg text-warning-text",
            )}
            data-testid="extra-translate-note"
          >
            {translate.note.text}
          </output>
        )}
        <ol className="m-0 flex list-none flex-col p-0">
          {extras.map((extra, index) => {
            const key = extra.id || `#${index}`
            const english = typing[key] ?? extra.text

            return (
              <li
                key={key}
                className={cn(look.listRow, "flex-wrap")}
                data-testid={`extra-${index}`}
              >
                {translating ? (
                  <Input
                    className="min-w-0 flex-1 font-regular"
                    aria-label={`Extra button ${index + 1} in ${language}`}
                    value={
                      extra.label
                        ? messageText({ spec: env.spec, responseId: extra.label, language })
                        : ""
                    }
                    placeholder={extra.text}
                    disabled={!extra.label}
                    data-testid={`extra-${index}-label`}
                    onChange={(e) =>
                      write(config, {
                        spec: (spec) =>
                          withExtraText({ spec, extra, language, text: e.target.value }),
                      })
                    }
                  />
                ) : (
                  <Input
                    className="min-w-0 flex-1 font-regular"
                    aria-label={`Extra button ${index + 1}`}
                    value={english}
                    placeholder="What the button says, e.g. Main menu"
                    data-testid={`extra-${index}-label`}
                    onChange={(e) => setTyping((t) => ({ ...t, [key]: e.target.value }))}
                    onBlur={() => {
                      const words = (typing[key] ?? extra.text).trim()

                      setTyping(({ [key]: _done, ...rest }) => rest)

                      if (words === "" || words === extra.text) return

                      if (!extra.label) {
                        // A button an older editor left without words: give it a response now.
                        const label = extraResponseId({
                          nodeId,
                          id: extra.id || extraId(words, config),
                          spec: env.spec,
                        })
                        const list = Array.isArray(config.extra_options) ? config.extra_options : []

                        write(
                          {
                            ...config,
                            extra_options: list.map((o, i) =>
                              i === index ? { id: extra.id || extraId(words, config), label } : o,
                            ),
                          },
                          {
                            spec: (spec) =>
                              withMessageText({
                                spec,
                                responseId: label,
                                language: DEFAULT_LANGUAGE,
                                text: words,
                              }),
                          },
                        )

                        return
                      }

                      write(config, {
                        spec: (spec) =>
                          withExtraText({ spec, extra, language: DEFAULT_LANGUAGE, text: words }),
                      })
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") e.currentTarget.blur()
                    }}
                  />
                )}
                <Button
                  variant="ghost"
                  size="icon-xs"
                  aria-label={`Remove extra button ${index + 1}`}
                  data-testid={`extra-${index}-remove`}
                  onClick={() => remove(extra.id)}
                >
                  <XIcon aria-hidden="true" />
                </Button>
                {!translating && extra.text.trim() === "" && english.trim() === "" && (
                  <span
                    className="basis-full pb-1 text-xs leading-xs text-warning-text"
                    data-testid={`extra-${index}-empty`}
                  >
                    Type what this button says, or remove it.
                  </span>
                )}
              </li>
            )
          })}
          {draft !== null && !translating && (
            <li className={look.listRow} data-testid="extra-new">
              <Input
                className="min-w-0 flex-1 font-regular"
                aria-label="New extra button"
                ref={focusOnMount}
                value={draft}
                placeholder="What the button says, e.g. Main menu"
                data-testid="extra-new-label"
                onChange={(e) => setDraft(e.target.value)}
                onBlur={() => add(draft)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") add(draft)

                  if (e.key === "Escape") setDraft(null)
                }}
              />
            </li>
          )}
        </ol>
        {!translating && draft === null && (
          <div className="px-1.5 py-1.5">
            <Button
              variant="ghost"
              size="sm"
              className="w-fit"
              data-testid="extra-add"
              onClick={() => setDraft("")}
            >
              + Add a button
            </Button>
          </div>
        )}
      </div>
      <div className={look.hint}>
        A button besides the answers, with its own way out, e.g. “Main menu”.
      </div>
    </div>
  )
}
