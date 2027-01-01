/** The conversations list's search and filters. */
import { MagnifyingGlassIcon } from "@phosphor-icons/react"
import { useEffect, useState } from "react"

import { graphTitleFor as graphTitle } from "@/entities/flow"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { useLatest } from "@/shared/hooks/use-latest"
import { isOneOf } from "@/shared/lib/guards"
import { languageTabs } from "@/shared/lib/languages"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/shared/ui/input-group"
import { OptionSelect } from "@/shared/ui/option-select"

import {
  isFiltered,
  MAX_SEARCH,
  NO_FILTERS,
  STATUSES,
  WHEN_LABELS,
  WHENS,
  type ConversationFilters,
} from "../../model/history/filters"
import { STATUS_LOOK } from "../../model/history/words"
import { card } from "../chat-look"

/** How long typing rests before the list is searched. */
const SEARCH_DELAY_MS = 300

export function ConversationToolbar({
  filters,
  graphs,
  onChange,
}: {
  filters: ConversationFilters
  graphs: readonly GraphOverview[]
  onChange: (filters: ConversationFilters) => void
}) {
  const { status, language, graphId } = filters
  const roots = graphs.filter((g) => g.kind === "ROOT").map((g) => g.graph_id)
  // A workflow in the address that the library does not list can still be seen and cleared.
  const workflows = graphId && !roots.includes(graphId) ? [...roots, graphId] : roots

  return (
    <search className={`${card} flex flex-wrap items-center gap-2.5 px-4 py-3`}>
      <SearchBox value={filters.search} onChange={(search) => onChange({ ...filters, search })} />
      <OptionSelect
        aria-label="Status"
        size="sm"
        value={status ?? ""}
        options={[
          { value: "", label: "Any status" },
          ...STATUSES.map((value) => ({ value, label: STATUS_LOOK[value].label })),
        ]}
        onValueChange={(value) =>
          onChange({ ...filters, status: isOneOf(STATUSES, value) ? value : null })
        }
      />
      <OptionSelect
        aria-label="Language"
        size="sm"
        value={language ?? ""}
        options={[
          { value: "", label: "Any language" },
          ...languageTabs(language ? [language] : []).map(({ code, name }) => ({
            value: code,
            label: name,
          })),
        ]}
        onValueChange={(value) => onChange({ ...filters, language: value || null })}
      />
      <OptionSelect
        aria-label="Workflow"
        size="sm"
        className="max-w-[220px]"
        value={graphId ?? ""}
        options={[
          { value: "", label: "Any workflow" },
          ...workflows.map((id) => ({ value: id, label: graphTitle(graphs, id) })),
        ]}
        onValueChange={(value) => onChange({ ...filters, graphId: value || null })}
      />
      <OptionSelect
        aria-label="Last activity"
        size="sm"
        value={filters.when}
        options={WHENS.map((value) => ({ value, label: WHEN_LABELS[value] }))}
        onValueChange={(value) => {
          if (isOneOf(WHENS, value)) onChange({ ...filters, when: value, from: null, to: null })
        }}
      />
      {filters.when === "dates" && (
        <>
          <DayInput
            label="From"
            value={filters.from}
            max={filters.to}
            onChange={(from) => onChange({ ...filters, from })}
          />
          <DayInput
            label="To"
            value={filters.to}
            min={filters.from}
            onChange={(to) => onChange({ ...filters, to })}
          />
        </>
      )}
      {isFiltered(filters) && (
        <Button variant="ghost" size="sm" onClick={() => onChange(NO_FILTERS)}>
          Clear
        </Button>
      )}
    </search>
  )
}

/** The search text, applied once typing rests; Enter applies it at once. */
function SearchBox({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const [text, setText] = useState(value)
  const [applied, setApplied] = useState(value)
  const typed = text.trim()
  const apply = useLatest((search: string) => {
    if (search !== value) onChange(search)
  })

  // Changed from outside (Clear, Back): the box follows, but never over what is being typed.
  if (value !== applied) {
    setApplied(value)

    if (value !== typed) setText(value)
  }

  useEffect(() => {
    const timer = window.setTimeout(() => apply.current(typed), SEARCH_DELAY_MS)

    return () => window.clearTimeout(timer)
  }, [typed, apply])

  return (
    <InputGroup className="h-8 w-full max-w-[280px]">
      <InputGroupAddon>
        <MagnifyingGlassIcon aria-hidden="true" />
      </InputGroupAddon>
      <InputGroupInput
        type="search"
        placeholder="Search words or last 4 digits"
        aria-label="Search conversations"
        autoComplete="off"
        maxLength={MAX_SEARCH}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") apply.current(typed)
        }}
      />
    </InputGroup>
  )
}

function DayInput({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string
  value: string | null
  min?: string | null
  max?: string | null
  onChange: (day: string | null) => void
}) {
  return (
    <label className="inline-flex items-center gap-1.5 text-sm leading-[18px] text-text-secondary">
      {label}
      <Input
        type="date"
        value={value ?? ""}
        min={min ?? undefined}
        max={max ?? undefined}
        onChange={(event) => onChange(event.target.value || null)}
        className="h-8 w-[150px] font-regular"
      />
    </label>
  )
}
