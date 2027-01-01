/**
 * The message is the field: every customer-facing text is a
 * plain, always-open "What the bot says" box. The response record behind it is created and
 * named after the node on the first keystroke (`<node>`, `<node>_<field>`), never shown.
 *
 * - Language tabs (English, हिन्दी, বাংলা, and any language the text already has); a tab with
 *   no text falls back to English at run time, which the tab says.
 * - "Translate" drafts the empty language tabs from the English text (`POST /translate`); the
 * drafts land in the tabs for the author to read and fix before saving.
 * - "Reuse an existing message" picks another response instead (the field's old dropdown).
 * - A message other steps use too says so, naming them: editing it changes them all.
 * - A detail no step before this one fills is a warning chip with a
 *   line under the box naming it, and "Add a lookup before it" puts a lookup in front of the
 *   step (and opens it). Validation lists the same problem (`model/graph/local-checks.ts`).
 * - A detail shown as a raw code although the catalog has words for it (a status) says so, with
 * "Say it in words" (every language of the message).
 *
 * Where inline create is not offered (unit renders, read-only views) the stored text is shown.
 */
import { useId, useMemo, useState } from "react"

import {
  useFilters,
  documentRefs,
  codedDetails,
  insertableDetails,
  pathName,
  sayInWords,
  withRememberedSlot,
  slugOf,
  uniqueId,
  nodeIds,
  specContext,
  specParams,
} from "@/entities/flow"
import type { JsonPath } from "@/entities/flow"
import { useFlowFacts } from "@/pages/draft/model/flow-facts"
import {
  templatePaths,
  type TemplateScope,
} from "@/pages/draft/model/settings/template-completions"
import { TemplateEditor } from "@/pages/draft/ui/settings/TemplateEditor"
import { useApi } from "@/shared/api/builder/api-context"
import { cn } from "@/shared/lib/cn"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"
import { isLanguageCode, languageTabs } from "@/shared/lib/languages"
import { Button } from "@/shared/ui/button"
import { OptionSelect } from "@/shared/ui/option-select"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

import { readLabelsTemplate } from "../../../model/editors/answers/answers"
import { useEditorEnv } from "../../../model/editors/env"
import { useInlineActions, type InlineActions } from "../../../model/editors/inline/actions"
import {
  BASE_LANGUAGE,
  hasResponse,
  messageLanguages,
  messagePreview,
  messageText,
  otherUsers,
  withMessageText,
} from "../../../model/editors/inline/message"
import { newResponseId } from "../../../model/editors/inline/model"
import * as look from "../../../model/editors/look"
import { slotsRead, unfilledSlotsAt } from "../../../model/graph/local-checks"
import { useLiveCheck } from "../env"
import { MessageProblems } from "./MessageProblems"

/** No node-local names: the default, shared so it is the same value every render. */
const NO_LOCALS: readonly string[] = []

/** A response the answers editor generated (a question's button texts): not a message to reuse. */
function isAnswerLabels(spec: JsonObject, id: string): boolean {
  return readLabelsTemplate(messageText({ spec, responseId: id })) !== null
}

/** The response id a node field holds, its label, path and test id. */
export interface MessageFieldProps {
  /** The response id in the field now ('' when none). */
  value: string
  /** The field's path in the node config (names a new response). */
  path: JsonPath
  onPick: (responseId: string) => void
  testId: string
  /** Names the box for screen readers ("What the bot asks"). */
  label: string
  placeholder?: string
  /** Names the template may read besides the document's (`item` for per-item labels). */
  locals?: readonly string[]
  /** Hide "Reuse an existing message" (a message only this field can hold, e.g. retries). */
  noReuse?: boolean
}

/** What the bot says for a node field: its words per language, checked as typed. */
export function MessageField(props: MessageFieldProps) {
  const inline = useInlineActions()
  const env = useEditorEnv()

  if (!inline) {
    const text = props.value ? messageText({ spec: env.spec, responseId: props.value }) : ""

    return (
      <div className="message-field" data-testid={props.testId}>
        <div className="message-readonly">
          {text || <span className="text-text-tertiary">No message yet.</span>}
        </div>
      </div>
    )
  }

  return <MessageEditor {...props} inline={inline} />
}

function MessageEditor({
  value,
  path,
  onPick,
  testId,
  label,
  placeholder,
  locals = NO_LOCALS,
  noReuse = false,
  inline,
}: MessageFieldProps & { inline: InlineActions }) {
  const reuseId = useId()
  const env = useEditorEnv()
  const filters = useFilters()
  const api = useApi()
  const [language, setLanguage] = useState(BASE_LANGUAGE)
  const [translating, setTranslating] = useState(false)
  const [translateNote, setTranslateNote] = useState<{ ok: boolean; text: string } | null>(null)
  const refs = useMemo(() => documentRefs(env.spec), [env.spec])
  const scope: TemplateScope = useMemo(
    () => ({
      filters: filters.data ?? [],
      ctx: Object.keys(specContext(env.spec)),
      params: Object.keys(specParams(env.spec)),
      paths: templatePaths(env.spec, env.catalog.types),
      types: env.catalog.types,
    }),
    [filters.data, env.spec, env.catalog.types],
  )
  const [focused, setFocused] = useState(false)
  const known = hasResponse(env.spec, value)
  const text = known ? messageText({ spec: env.spec, responseId: value, language }) : ""
  const english = known ? messageText({ spec: env.spec, responseId: value }) : ""
  const tabs = languageTabs(known ? messageLanguages(env.spec, value) : [])
  // Other steps saying the same message, by name; never this step itself (a new
  // step is keyed in the document by its generated id, not its canvas id).
  const shared = known
    ? otherUsers({
        spec: env.spec,
        responseId: value,
        nodeId: env.documentId ?? env.nodeId,
      }).flatMap((id) => (id === env.nodeId ? [] : [env.nameOf?.(id) ?? "another step"]))
    : []
  const facts = useFlowFacts(env.spec, env.catalog.subgraphs)
  const unfilled = useMemo(() => {
    const read = new Set(slotsRead(english))

    if (read.size === 0) return new Set<string>()

    const at = unfilledSlotsAt({ spec: env.spec, nodeId: env.documentId ?? env.nodeId, facts })

    return new Set([...at].filter((slot) => read.has(slot)))
  }, [english, env.spec, env.documentId, env.nodeId, facts])
  const coded = useMemo(
    () =>
      english.trim()
        ? codedDetails(english, insertableDetails({ spec: env.spec, types: env.catalog.types }))
        : [],
    [english, env.spec, env.catalog.types],
  )
  const yamlPath = `responses.${value || newResponseId({ nodeId: env.nodeId, path, taken: refs.responses })}.text.${language}.default`
  const check = useLiveCheck(
    text.trim() ? `${yamlPath}\u0000${locals.join(",")}\u0000${text}` : null,
    () => env.checkTemplate({ text, yamlPath, locals }),
  )

  // The languages still empty: what "Translate" fills (a written tab is never overwritten).
  const missing = tabs.flatMap((t) =>
    t.code !== BASE_LANGUAGE &&
    isLanguageCode(t.code) &&
    messageText({ spec: env.spec, responseId: value, language: t.code }).trim() === ""
      ? [t.code]
      : [],
  )
  const names = (codes: readonly string[]) =>
    codes.map((c) => tabs.find((t) => t.code === c)?.name ?? c).join(", ")

  const translate = async () => {
    if (!known || english.trim() === "" || missing.length === 0) return

    setTranslating(true)
    setTranslateNote(null)
    const result = await api.translate({ texts: [english], from: BASE_LANGUAGE, to: missing })

    setTranslating(false)

    if (!result.ok) {
      setTranslateNote({
        ok: false,
        text: `Could not translate: ${result.error.detail || result.error.code}`,
      })

      return
    }

    const drafts = missing.flatMap((code) => {
      const draft = result.data.translations[code]?.[0]

      return typeof draft === "string" && draft.trim() !== "" ? [{ code, draft }] : []
    })
    const filled = drafts.map((d) => d.code)

    if (drafts.length > 0) {
      inline.editSpec((spec) =>
        drafts.reduce(
          (next, d) =>
            withMessageText({ spec: next, responseId: value, language: d.code, text: d.draft }),
          spec,
        ),
      )
    }

    const failed = missing.filter((code) => !filled.includes(code))

    setTranslateNote(
      filled.length > 0
        ? {
            ok: true,
            text: `Drafted ${names(filled)}: read each tab and fix it before you save.${failed.length > 0 ? ` Not drafted: ${names(failed)}.` : ""}`,
          }
        : { ok: false, text: `No draft came back for ${names(failed)}; write it yourself.` },
    )

    if (filled[0]) setLanguage(filled[0])
  }

  const write = (next: string) => {
    if (known) {
      inline.editSpec((spec) => withMessageText({ spec, responseId: value, language, text: next }))

      return
    }

    const id = newResponseId({ nodeId: env.nodeId, path, taken: refs.responses })

    inline.editSpec((spec) => withMessageText({ spec, responseId: id, language, text: next }))
    onPick(id)
  }

  return (
    <div className="message-field flex flex-col gap-2" data-testid={testId}>
      <div
        className={cn(
          "flex flex-col overflow-hidden rounded-md border border-border-strong bg-surface focus-within:border-primary focus-within:ring-3 focus-within:ring-blue-100",
          // The message box and its footer sit inside the card (settings/TemplateEditor).
          "[&_.detail-text]:min-h-16 [&_.detail-text]:rounded-none [&_.detail-text]:border-0 [&_.detail-text]:px-2.75 [&_.detail-text]:py-2.25 [&_.detail-text]:text-sm [&_.detail-text]:leading-5 [&_.detail-text:focus]:outline-none",
          "[&_.template-footer]:m-0 [&_.template-footer]:px-1.5 [&_.template-footer]:pt-0 [&_.template-footer]:pb-1.5",
          "[&_.template-footer>button]:h-6! [&_.template-footer>button]:min-h-0! [&_.template-footer>button]:rounded-[5px]! [&_.template-footer>button]:border-0! [&_.template-footer>button]:bg-transparent! [&_.template-footer>button]:px-2! [&_.template-footer>button]:text-xs! [&_.template-footer>button]:font-medium! [&_.template-footer>button]:text-text-secondary! [&_.template-footer>button:hover]:bg-subtle!",
          "[&_.insert-menu>button]:h-6! [&_.insert-menu>button]:min-h-0! [&_.insert-menu>button]:rounded-[5px]! [&_.insert-menu>button]:border-0! [&_.insert-menu>button]:bg-transparent! [&_.insert-menu>button]:px-2! [&_.insert-menu>button]:text-xs! [&_.insert-menu>button]:font-medium! [&_.insert-menu>button]:text-text-secondary! [&_.insert-menu>button:hover]:bg-subtle!",
        )}
      >
        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-subtle p-1">
          <ToggleGroup
            variant="segmented"
            aria-label={`${label}: language`}
            value={[language]}
            onValueChange={(next) => {
              const picked = tabs.find((t) => next.includes(t.code))

              if (picked) setLanguage(picked.code)
            }}
          >
            {tabs.map((tab) => {
              const filled =
                known &&
                messageText({ spec: env.spec, responseId: value, language: tab.code }).trim() !== ""

              return (
                <ToggleGroupItem
                  key={tab.code}
                  value={tab.code}
                  data-filled={filled ? "" : undefined}
                  data-testid={`${testId}-lang-${tab.code}`}
                >
                  {tab.name}
                  {/* A written language shows a green dot. */}
                  {filled ? (
                    <span aria-hidden="true" className="size-1.5 rounded-full bg-success" />
                  ) : null}
                </ToggleGroupItem>
              )
            })}
          </ToggleGroup>
          <Button
            variant="ghost"
            size="sm"
            className="ml-auto text-primary hover:text-primary"
            disabled={translating || !known || english.trim() === "" || missing.length === 0}
            title={
              missing.length === 0
                ? "Every language is written"
                : "Drafts the empty languages from the English text, for you to review before saving"
            }
            data-testid={`${testId}-translate`}
            onClick={() => void translate()}
          >
            {translating ? "Translating…" : "Translate"}
          </Button>
        </div>
        {translateNote && (
          <output
            className={cn(
              "block border-b border-border px-2.75 py-1.5 text-xs leading-xs",
              translateNote.ok ? "text-text-tertiary" : "bg-warning-bg text-warning-text",
            )}
            data-testid={`${testId}-translate-note`}
          >
            {translateNote.text}
          </output>
        )}
        <TemplateEditor
          value={text}
          onChange={write}
          document={env.spec}
          yamlPath={yamlPath}
          scope={scope}
          hideCheck
          testId={`${testId}-editor`}
          ariaLabel={label}
          placeholder={placeholder && language === BASE_LANGUAGE ? placeholder : undefined}
          locals={locals}
          onRemember={(_, slot) => inline.editSpec((spec) => withRememberedSlot({ spec, slot }))}
          onFocusChange={setFocused}
          unfilled={unfilled}
        />
      </div>
      {coded.map((c) => (
        <div key={c.path} className={look.note.warning} data-testid={`${testId}-coded`}>
          “{c.name}” shows customers a code{c.example ? ` (like ${c.example})` : ""}.{" "}
          <Button
            variant="link"
            size="sm"
            data-testid={`${testId}-say-in-words`}
            onClick={() =>
              inline.editSpec((spec) =>
                messageLanguages(spec, value).reduce(
                  (next, code) =>
                    withMessageText({
                      spec: next,
                      responseId: value,
                      language: code,
                      text: sayInWords({
                        text: messageText({ spec: next, responseId: value, language: code }),
                        path: c.path,
                        words: c.words,
                      }),
                    }),
                  spec,
                ),
              )
            }
          >
            Say it in words
          </Button>
        </div>
      ))}
      {unfilled.size > 0 && (
        <UnfilledDetails
          names={[...unfilled].map((slot) =>
            pathName({ path: `ctx.${slot}`, spec: env.spec, types: env.catalog.types }),
          )}
          testId={`${testId}-unfilled`}
          onAddLookup={
            inline.insertBefore
              ? () => {
                  const name = pathName({
                    path: `ctx.${defined([...unfilled][0], "[...unfilled][0]")}`,
                    spec: env.spec,
                    types: env.catalog.types,
                  })
                  const taken = nodeIds(env.spec)

                  inline.insertBefore?.({
                    type: "FETCH",
                    id: uniqueId(slugOf({ name: `look up ${name}`, fallback: "lookup" }), taken),
                    title: `Look up ${name}`,
                  })
                }
              : undefined
          }
        />
      )}
      {language !== BASE_LANGUAGE && text === "" && english !== "" && (
        <div className="text-xs leading-xs text-text-tertiary">
          Not written yet: customers in this language see the English text.
        </div>
      )}
      {/* Only a problem is worth a line, and never while typing. */}
      {text.trim() !== "" && !focused && check.status === "invalid" && (
        <MessageProblems
          text={text}
          locals={locals}
          diagnostics={check.diagnostics}
          testId={`check-${testId}`}
          onRemember={(slot) => inline.editSpec((spec) => withRememberedSlot({ spec, slot }))}
        />
      )}
      {shared.length > 0 && (
        <div className={look.note.warning} data-testid={`${testId}-shared`}>
          Also said by {shared.map((n) => `‘${n}’`).join(", ")}: a change here changes it there too.
        </div>
      )}
      {!noReuse && refs.responses.length > 0 && (
        <label
          htmlFor={reuseId}
          className="flex items-center gap-2 text-xs leading-xs text-text-tertiary"
        >
          <span className="shrink-0">Reuse an existing message</span>
          <OptionSelect
            id={reuseId}
            className="min-w-0 flex-1 font-regular"
            aria-label={`${label}: reuse an existing message`}
            value={known ? value : ""}
            data-testid={`${testId}-reuse`}
            onValueChange={(next) => {
              if (next) onPick(next)
            }}
            options={[
              { value: "", label: known ? "—" : "— none —" },
              ...refs.responses.flatMap((id) =>
                isAnswerLabels(env.spec, id)
                  ? []
                  : [{ value: id, label: messagePreview({ spec: env.spec, responseId: id }) }],
              ),
            ]}
          />
        </label>
      )}
    </div>
  )
}

/** The line under a message that reads details no earlier step fills. */
function UnfilledDetails({
  names,
  testId,
  onAddLookup,
}: {
  names: readonly string[]
  testId: string
  onAddLookup: (() => void) | undefined
}) {
  const quoted = names.map((n) => `“${n}”`).join(", ")

  return (
    <div className={look.note.warning} data-testid={testId}>
      {quoted} {names.length === 1 ? "is" : "are"} not filled by any step before this one, so the
      message cannot be written yet.{" "}
      {onAddLookup && (
        <Button variant="link" size="sm" data-testid={`${testId}-add-lookup`} onClick={onAddLookup}>
          Add a lookup before it
        </Button>
      )}
    </div>
  )
}
