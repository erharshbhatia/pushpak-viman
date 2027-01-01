/**
 * "Compare and export": pick any two versions (or a version and your
 * draft) to see what changed, and view or download a version's graph.yaml or tests.yaml.
 */
import { useState } from "react"
import { useNavigate } from "react-router-dom"

import { ExportVersion } from "@/features/export-version"
import type { VersionSummary } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import { Button } from "@/shared/ui/button"
import { OptionSelect } from "@/shared/ui/option-select"

export function CompareAndExport({
  graphId,
  versions,
  hasDraft,
}: {
  graphId: string
  versions: VersionSummary[]
  hasDraft: boolean
}) {
  const numbers = versions.map((v) => v.version)

  return (
    <div className="divide-y divide-border">
      <DiffPicker graphId={graphId} numbers={numbers} hasDraft={hasDraft} />
      <ExportVersion
        graphId={graphId}
        versions={numbers}
        className="px-5 py-3.5"
        label={
          <h3 className="w-[84px] shrink-0 text-sm leading-[18px] font-medium text-text">Export</h3>
        }
      />
    </div>
  )
}

/** A row: its name in a fixed column, then its controls. */
function Row({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-3 px-5 py-3.5">
      <h3 className="w-[84px] shrink-0 text-sm leading-[18px] font-medium text-text">{name}</h3>
      {children}
    </div>
  )
}

/** Pick any two versions (or a version and the draft) to diff. */
function DiffPicker({
  graphId,
  numbers,
  hasDraft,
}: {
  graphId: string
  numbers: number[]
  hasDraft: boolean
}) {
  const navigate = useNavigate()
  const [a, setA] = useState<number>(numbers[1] ?? numbers[0] ?? 1)
  const [b, setB] = useState<string>(hasDraft ? "draft" : String(numbers[0] ?? 1))
  const versionOptions = numbers.map((v) => ({ value: String(v), label: `Version ${v}` }))

  return (
    <section data-testid="diff-picker">
      <Row name="Compare">
        <OptionSelect
          aria-label="Diff from"
          size="sm"
          className="w-[180px] text-sm"
          value={String(a)}
          options={versionOptions}
          onValueChange={(next) => setA(Number(next))}
        />
        <span className="text-sm leading-[18px] text-text-tertiary">with</span>
        <OptionSelect
          aria-label="Diff to"
          size="sm"
          className="w-[180px] text-sm"
          value={b}
          options={
            hasDraft ? [{ value: "draft", label: "Your draft" }, ...versionOptions] : versionOptions
          }
          onValueChange={setB}
        />
        <Button
          variant="outline"
          size="sm"
          onClick={() =>
            void navigate(routes.diff({ graphId, a, b: b === "draft" ? "draft" : Number(b) }))
          }
        >
          Show what changed
        </Button>
      </Row>
    </section>
  )
}
