/**
 * WAIT_EVENT in plain words: "Waiting for" (the event source,
 * by name, picked for the author from the action before it that starts those updates), "Stop
 * waiting after…", and early signals of that source only. The wait also says which request it
 * waits for (`key`, V037): filled by default from the reference the action before it
 * returned and shown in plain words ("the reply about this restart request"), changeable from the
 * references earlier actions return; the formula stays behind "Show formula". A document with
 * no key shows the suggestion and waits for the author to confirm it. The update is saved
 * under the step's name with the source's payload type.
 */
import { useEffect, useId, useRef } from "react"

import { textOf, yamlPathOf, storyNodeNameIn as nodeNameIn, humanise } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { OptionSelect } from "@/shared/ui/option-select"

import { useNodeWriter } from "../../../model/editors/autofill/use-auto-save"
import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import type { FieldDef, NodeEditorProps } from "../../../model/editors/types"
import { deriveWait, hintsFor } from "../../../model/editors/waits/derive"
import { defaultKey, keyChoices, type KeyChoice } from "../../../model/graph/wait-key"
import { FormulaReveal } from "../../values/FormulaReveal"
import { FieldsForm } from "../FieldsForm"
import { CelInput } from "../widgets/CelInput"

/** How long a WAIT_EVENT waits before it gives up. */
export const WAIT_TIMEOUT: FieldDef = {
  kind: "duration",
  path: ["timeout"],
  label: "Stop waiting after…",
  help: "Then the step takes its “If no update arrives in time” way out. Coming back to this step starts the time again.",
}
/** Early signals a WAIT_EVENT routes on while it keeps waiting. */
export const WAIT_HINTS: FieldDef = {
  kind: "hintList",
  path: ["hints"],
  label: "Early signals (optional)",
  help: "An early, unconfirmed signal gets its own way out; the step keeps waiting for the real update.",
}

/** The WAIT_EVENT editor: what it waits for, which request, and for how long. */
export function WaitEditor({ nodeId, config, onChange }: NodeEditorProps) {
  const sourceId = useId()
  const env = useEditorEnv()
  const write = useNodeWriter(onChange)
  const sources = env.catalog.eventSources
  const tools = env.catalog.tools
  const source = textOf(config.source)
  const link = source ? deriveWait({ spec: env.spec, tools, sources, nodeId, source }) : null
  const authoritative = sources.filter((s) => s.kind === "AUTHORITATIVE")
  const hints = source ? hintsFor(sources, source) : []
  const nameOf = (name: string) =>
    sources.find((s) => s.name === name)?.title?.trim() || `Updates on ${humanise(name)}`

  const key = textOf(config.key).trim()
  const choices = source ? keyChoices({ spec: env.spec, tools, source, nodeId }) : []
  const suggested = choices[0] ?? null

  const pick = (next: string) => {
    const out: JsonObject = { ...config, source: next }

    // A key names the previous source's request: start again from the new source's default.
    if (next !== source) {
      delete out.key
      const fresh = next ? defaultKey({ spec: env.spec, tools, source: next, nodeId }) : null

      if (fresh) out.key = fresh.key
    }

    write(out, { refresh: true })
  }
  const setKey = (next: string) => write({ ...config, key: next }, { refresh: true })

  // A new wait picks its source from the action before it that starts updates, once.
  const filled = useRef<string | null>(null)

  useEffect(() => {
    if (filled.current === nodeId || !env.inline || source !== "") return

    const derived = deriveWait({ spec: env.spec, tools, sources, nodeId })

    if (!derived) return

    filled.current = nodeId
    const fresh = defaultKey({ spec: env.spec, tools, source: derived.source, nodeId })

    const next: JsonObject = { ...config, source: derived.source }

    if (fresh) next.key = fresh.key

    write(next, { refresh: true })
  })

  return (
    <div className="wait" data-testid="wait">
      <div className="field">
        <label htmlFor={sourceId} className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <span className="field-label">Waiting for</span>
          <OptionSelect
            id={sourceId}
            className="w-full font-regular"
            value={source}
            data-testid="field-source"
            onValueChange={pick}
            options={[
              { value: "", label: "— pick what to wait for —" },
              ...[
                ...authoritative.map((s) => s.name),
                ...(source && !authoritative.some((s) => s.name === source) ? [source] : []),
              ].map((name) => ({ value: name, label: nameOf(name) })),
            ]}
          />
        </label>
        {link && (
          <div className="text-xs leading-xs text-text-tertiary" data-testid="wait-linked">
            Waiting for updates on the request made in “
            {env.nameOf?.(link.act) ?? nodeNameIn({ spec: env.spec, id: link.act })}”.
          </div>
        )}
        {source !== "" && !link && (
          <div className={look.note.warning} data-testid="wait-unlinked">
            No step before this one starts {nameOf(source).toLowerCase()}: put the action that does
            before this wait.
          </div>
        )}
      </div>
      {source !== "" && link && (
        <WaitKey
          nodeId={nodeId}
          graphId={env.graphId}
          value={key}
          choices={choices}
          suggested={suggested}
          actName={(id) => env.nameOf?.(id) ?? nodeNameIn({ spec: env.spec, id })}
          onChange={setKey}
        />
      )}
      <FieldsForm
        fields={
          hints.length > 0 || (Array.isArray(config.hints) && config.hints.length > 0)
            ? [WAIT_TIMEOUT, WAIT_HINTS]
            : [WAIT_TIMEOUT]
        }
        scope={config}
        onChange={(next) => write(next)}
        base={[]}
      />
    </div>
  )
}

const wordsOf = (path: string) =>
  path
    .replace(/^ctx\./, "")
    .split(".")
    .map(humanise)
    .join(" › ")

/** "this restart request": the result field the update is about, in words. */
const aboutWords = (reference: string) => `this ${humanise(reference).toLowerCase()}`

interface WaitKeyProps {
  nodeId: string
  graphId: string
  /** The key the document has ('' when none). */
  value: string
  choices: readonly KeyChoice[]
  suggested: KeyChoice | null
  actName: (id: string) => string
  onChange: (key: string) => void
}

/**
 * Which request the wait is about. The default is visible: a wait with no key shows
 * the suggestion and a button to confirm it; nothing is filled behind the author's back.
 */
function WaitKey({ nodeId, graphId, value, choices, suggested, actName, onChange }: WaitKeyProps) {
  const keyId = useId()
  const env = useEditorEnv()

  if (value === "") {
    return suggested ? (
      <div className={look.note.warning} data-testid="wait-key-suggested">
        Not saying which request this waits for yet. Suggested: the reply about{" "}
        <strong>{aboutWords(suggested.reference)}</strong> (reference from “{actName(suggested.act)}
        ”).{" "}
        <Button
          variant="link"
          size="sm"
          data-testid="wait-key-confirm"
          onClick={() => onChange(suggested.key)}
        >
          Use this
        </Button>
      </div>
    ) : (
      <div className={look.note.warning} data-testid="wait-key-missing">
        Nothing before this wait returns a reference to wait for: the action that starts these
        updates needs to save its result under a name.
      </div>
    )
  }

  const current = choices.find((c) => c.key === value)

  return (
    <div className="field" data-testid="wait-key">
      <label htmlFor={keyId} className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <span className="field-label">Waits for</span>
        <OptionSelect
          id={keyId}
          className="w-full font-regular"
          value={value}
          data-testid="field-key"
          onValueChange={onChange}
          options={[
            ...(current ? [] : [{ value, label: `${wordsOf(value)} (your own)` }]),
            ...choices.map((c) => ({
              value: c.key,
              label: `the reply about ${aboutWords(c.reference)} (from “${actName(c.act)}”)`,
            })),
          ]}
        />
      </label>
      <div className="text-xs leading-xs text-text-tertiary" data-testid="wait-key-words">
        Waits for: the reply about{" "}
        <strong>{current ? aboutWords(current.reference) : wordsOf(value)}</strong>
        {current ? ` (reference from “${actName(current.act)}”)` : ""}.
      </div>
      <FormulaReveal
        storeKey={`${graphId}:${yamlPathOf(nodeId, ["key"])}`}
        summary="Set from a saved detail"
        testId="field-key-formula"
      >
        <CelInput
          id={`wait-key-${nodeId}`}
          value={value}
          onChange={onChange}
          yamlPath={yamlPathOf(env.nodeId, ["key"])}
          testId="field-key-formula"
        />
      </FormulaReveal>
    </div>
  )
}
