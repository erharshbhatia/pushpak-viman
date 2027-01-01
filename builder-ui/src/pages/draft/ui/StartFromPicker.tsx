/**
 * "Start from: (•) Blank ( ) A template ( ) A copy of…" on the New graph page. Graphs are listed
 * by name, grouped as customer workflows and
 * reusable parts; a copy takes the live version unless the author opens "Copy an older
 * version…". Reports the chosen source and whether it is complete.
 */
import { useState } from "react"

import { graphTitle, kindGroup } from "@/entities/flow"
import { defaultCopyVersion, VersionSelect } from "@/entities/version"
import { TEMPLATES } from "@/features/start-workflow"
import type { StartSource } from "@/features/start-workflow"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import { OptionSelect } from "@/shared/ui/option-select"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

import { hint, label } from "./look"

type Mode = "blank" | "template" | "copy"

/** One way to start: its value and its words on the control. */
interface ModeRow {
  value: Mode
  text: string
}

/** The ways to start, in the order the segmented control shows them. */
const MODES = [
  { value: "blank", text: "Blank" },
  { value: "template", text: "A template" },
  { value: "copy", text: "A copy of another workflow" },
] as const satisfies readonly ModeRow[]

/** Picks how a new workflow starts: blank, a template, or a copy of another one. */
export function StartFromPicker({
  graphs,
  onChange,
}: {
  graphs: readonly GraphOverview[]
  /** The chosen source and whether it is complete (a copy needs a graph). */
  onChange: (source: StartSource, ready: boolean) => void
}) {
  const [mode, setMode] = useState<Mode>("blank")
  const [templateId, setTemplateId] = useState(TEMPLATES[0]?.id ?? "")
  const [copyId, setCopyId] = useState("")
  const [copyVersion, setCopyVersion] = useState("")
  const copied = graphs.find((g) => g.graph_id === copyId)
  const groups = ["Customer workflows", "Reusable parts"].map((group) => ({
    group,
    items: graphs
      .filter((g) => kindGroup(g.kind) === group)
      .toSorted((a, b) => graphTitle(a).localeCompare(graphTitle(b))),
  }))
  const template = TEMPLATES.find((t) => t.id === templateId)

  const report = (next: {
    mode?: Mode
    templateId?: string
    copyId?: string
    copyVersion?: string
  }) => {
    const m = next.mode ?? mode
    const t = next.templateId ?? templateId
    const g = next.copyId ?? copyId
    const v = next.copyVersion ?? copyVersion

    if (m === "blank") onChange({ from: "blank" }, true)
    else if (m === "template") onChange({ from: "template", templateId: t }, true)
    else if (g && v)
      onChange({ from: "copy", graphId: g, version: v === "draft" ? "draft" : Number(v) }, true)
    else onChange({ from: "blank" }, false)
  }

  const pickGraph = (graphId: string) => {
    const version = defaultCopyVersion(graphs.find((g) => g.graph_id === graphId))

    setCopyId(graphId)
    setCopyVersion(version)
    report({ copyId: graphId, copyVersion: version })
  }

  return (
    <fieldset className="flex min-w-0 flex-col gap-2.5" data-testid="start-from">
      <legend className={cn(label, "mb-2.5")}>Start from</legend>
      <ToggleGroup
        variant="segmented"
        aria-label="Start from"
        className="flex-wrap"
        value={[mode]}
        onValueChange={(next) => {
          const picked = MODES.find((m) => next.includes(m.value))

          if (!picked) return

          setMode(picked.value)
          report({ mode: picked.value })
        }}
      >
        {MODES.map((m) => (
          <ToggleGroupItem key={m.value} value={m.value} data-testid={`start-from-${m.value}`}>
            {m.text}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      {mode === "template" && (
        <div className="flex flex-col gap-1.5">
          <OptionSelect
            className="w-full font-regular"
            aria-label="Template"
            data-testid="start-template"
            value={templateId}
            onValueChange={(next) => {
              setTemplateId(next)
              report({ templateId: next })
            }}
            options={TEMPLATES.map((t) => ({ value: t.id, label: t.title }))}
          />
          <p className={hint}>{template?.description}</p>
        </div>
      )}
      {mode === "copy" && (
        <div className="flex flex-col gap-1.5">
          <OptionSelect
            className="w-full font-regular"
            aria-label="Workflow to copy"
            data-testid="start-copy-graph"
            value={copyId}
            onValueChange={pickGraph}
            options={[
              { value: "", label: "choose a workflow…" },
              ...groups.flatMap(({ group, items }) =>
                items.length === 0
                  ? []
                  : [
                      {
                        group,
                        options: items.map((g) => ({
                          value: g.graph_id,
                          label: <span title={g.graph_id}>{graphTitle(g)}</span>,
                        })),
                      },
                    ],
              ),
            ]}
          />
          {copied && (
            <details>
              <summary className="w-fit cursor-pointer text-xs leading-xs text-text-secondary hover:text-text">
                Copy an older version…
              </summary>
              <VersionSelect
                graph={copied}
                value={copyVersion}
                className="mt-1.5 w-full"
                onChange={(v) => {
                  setCopyVersion(v)
                  report({ copyVersion: v })
                }}
              />
            </details>
          )}
          <p className={hint}>
            The copy keeps every message as it is and gets its own way to start.
          </p>
        </div>
      )}
    </fieldset>
  )
}
