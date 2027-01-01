/**
 * HANDOFF reasons as plain chips: type a reason
 * in your words and press Enter (or pick one used elsewhere); the code is made from the words
 * and never shown ("Customer asked for a person" → `CUSTOMER_ASKED_FOR_A_PERSON`). The chips
 * are written as the CEL list the engine reads (`['A', 'B']`). A stored value that is an
 * expression stays a formula.
 */
import { XIcon } from "@phosphor-icons/react"
import { QueryClientContext, useQueries, type UseQueryResult } from "@tanstack/react-query"
import { useContext, useMemo, useState, type ReactNode } from "react"

import { cleared, humanise, specNode } from "@/entities/flow"
import { useApi } from "@/shared/api/builder/api-context"
import type { GraphVersion } from "@/shared/api/builder/dto"
import { useGraphs, versionQuery } from "@/shared/api/builder/queries"
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { Toggle } from "@/shared/ui/toggle"

import { useEditorEnv } from "../../model/editors/env"
import type { EditorEnv } from "../../model/editors/types"
import {
  normaliseCode,
  readReasonCodes,
  reasonCodesIn,
  toggleCode,
  writeReasonCodes,
} from "../../model/values/reason-codes"
import { CelInput } from "../editors/widgets/CelInput"
import { FormulaReveal } from "./FormulaReveal"

/** Codes the latest version of every stored graph uses (each version is fetched once). */
function useKnownReasonCodes(current: JsonObject): string[] {
  const api = useApi()
  const graphs = useGraphs()
  const latest = (graphs.data ?? []).flatMap((g) => {
    const version = Math.max(0, ...g.versions.map((v) => v.version))

    return version > 0 ? [{ id: g.graph_id, version }] : []
  })
  const specs = useQueries({
    queries: latest.map((g) => {
      const { queryKey, queryFn } = versionQuery({ api, graphId: g.id, version: g.version })

      return { queryKey, queryFn, staleTime: Infinity }
    }),
    combine: loadedSpecs,
  })

  return useMemo(() => reasonCodesIn([current, ...specs]), [current, specs])
}

/**
 * The specs loaded so far. The query client shares the combined value structurally, so the
 * array keeps its identity until another spec loads.
 */
function loadedSpecs(results: UseQueryResult<GraphVersion>[]): JsonObject[] {
  return results.flatMap((v) => (v.data?.spec ? [v.data.spec] : []))
}

/** Hands the codes other graphs use to `children` (fetching needs the app's query client). */
function KnownCodes({
  spec,
  children,
}: {
  spec: JsonObject
  children: (codes: string[]) => ReactNode
}) {
  return <>{children(useKnownReasonCodes(spec))}</>
}

/** The reasons the engine lists for the team this step hands over to, as codes (suggestions first). */
function teamReasonCodes(env: EditorEnv): string[] {
  const queue = specNode(env.spec, env.documentId ?? env.nodeId)?.stored.queue
  const team = env.catalog.teams.find((t) => t.name === queue)

  return (team?.reasons ?? []).flatMap((reason) => {
    const code = normaliseCode(reason)

    return code !== "" ? [code] : []
  })
}

/** HANDOFF reason codes as chips, with suggestions from the team and other graphs. */
export function ReasonCodesInput(props: {
  id: string
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
  yamlPath: string
  testId: string
}) {
  const env = useEditorEnv()
  const online = useContext(QueryClientContext) !== undefined
  const own = teamReasonCodes(env)
  const withOwn = (known: readonly string[]) => [...own, ...known.filter((c) => !own.includes(c))]

  if (!online)
    return <ReasonCodeTags {...props} own={own} known={withOwn(reasonCodesIn([env.spec]))} />

  return (
    <KnownCodes spec={env.spec}>
      {(known) => <ReasonCodeTags {...props} own={own} known={withOwn(known)} />}
    </KnownCodes>
  )
}

/** No team reasons: the default of `own`, one array for every render. */
const NO_CODES: readonly string[] = []

function ReasonCodeTags({
  id,
  value,
  onChange,
  yamlPath,
  testId,
  known,
  own = NO_CODES,
}: {
  id: string
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
  yamlPath: string
  testId: string
  known: readonly string[]
  /** The chosen team's own reasons, offered as chips to click. */
  own?: readonly string[]
}) {
  const [draft, setDraft] = useState("")
  const [asFormula, setAsFormula] = useState(false)

  const codes = readReasonCodes(value)

  if (codes === null || asFormula) {
    return (
      <div>
        <FormulaReveal storeKey={yamlPath} summary="Reasons set by a formula" testId={testId}>
          <CelInput
            id={id}
            value={typeof value === "string" ? value : ""}
            onChange={(text) => onChange(text.trim() === "" ? cleared(value) : text)}
            yamlPath={yamlPath}
            placeholder="a list of codes, e.g. ['NOT_FOUND']"
            testId={`${testId}-formula`}
          />
        </FormulaReveal>
        {codes !== null && (
          <Button variant="link" size="sm" onClick={() => setAsFormula(false)}>
            back to tags
          </Button>
        )}
      </div>
    )
  }

  const listId = `${id}-codes`

  const add = (raw: string) => {
    const code = normaliseCode(raw)

    if (code && !codes.includes(code)) onChange(writeReasonCodes([...codes, code]))

    setDraft("")
  }
  const set = (next: string[]) =>
    onChange(next.length > 0 ? writeReasonCodes(next) : cleared(value))

  return (
    <div className="tags" data-testid={testId}>
      {own.length > 0 && (
        <div className="reason-chips" data-testid={`${testId}-team-reasons`}>
          <span className="text-xs leading-xs text-text-tertiary">This team takes:</span>
          {own.map((code) => (
            <Toggle
              key={code}
              variant="outline"
              size="sm"
              pressed={codes.includes(code)}
              data-testid={`${testId}-team-reason`}
              title={code}
              onPressedChange={() => set(toggleCode(codes, code))}
            >
              {humanise(code)}
            </Toggle>
          ))}
        </div>
      )}
      {codes.map((code) => (
        <span key={code} className="tag" data-testid={`${testId}-tag`} title={code}>
          {humanise(code)}
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`Remove ${humanise(code)}`}
            onClick={() => {
              const rest = codes.filter((c) => c !== code)

              onChange(rest.length > 0 ? writeReasonCodes(rest) : cleared(value))
            }}
          >
            <XIcon aria-hidden="true" />
          </Button>
        </span>
      ))}
      <Input
        className="font-regular"
        id={id}
        list={listId}
        value={draft}
        placeholder={codes.length === 0 ? "e.g. Customer asked for a person" : "add another"}
        aria-label="add a reason"
        data-testid={`${testId}-add`}
        onChange={(e) => {
          const text = e.target.value
          const native = e.nativeEvent
          // Picking a suggestion replaces the text at once (not typed): add it straight away.
          const picked = !("inputType" in native) || native.inputType === "insertReplacementText"

          if (picked && known.includes(text)) add(text)
          else setDraft(text)
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault()
            add(draft)
          } else if (e.key === "Backspace" && draft === "" && codes.length > 0) {
            onChange(codes.length > 1 ? writeReasonCodes(codes.slice(0, -1)) : cleared(value))
          }
        }}
        onBlur={() => {
          if (draft.trim()) add(draft)
        }}
      />
      <datalist id={listId}>
        {known.flatMap((c) =>
          codes.includes(c)
            ? []
            : [
                <option key={c} value={c}>
                  {humanise(c)}
                </option>,
              ],
        )}
      </datalist>
      <Button variant="link" size="sm" onClick={() => setAsFormula(true)}>
        edit as formula
      </Button>
      {codes.length === 0 && (
        <div className="check rounded-md border border-warning-border bg-warning-bg px-2.5 py-1.5 text-xs leading-xs text-warning-text">
          add at least one reason
        </div>
      )}
    </div>
  )
}
