/**
 * View a stored version's graph.yaml or tests.yaml here, or download it as
 * `<graph>@<version>.<file>.yaml`. With more than one version, a picker chooses which.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useState, type ReactNode } from "react"

import { useApi } from "@/shared/api/builder/api-context"
import { isApiError } from "@/shared/api/builder/errors"
import { exportQuery, useExport, type ExportFile } from "@/shared/api/builder/queries"
import { cn } from "@/shared/lib/cn"
import { downloadText } from "@/shared/lib/download"
import { isOneOf } from "@/shared/lib/guards"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { OptionSelect } from "@/shared/ui/option-select"

const EXPORT_FILES = ["graph", "tests"] as const satisfies readonly ExportFile[]

/** View a version's YAML here, or download it as `<graph>@<version>.<file>.yaml`. */
export function ExportVersion({
  graphId,
  versions,
  label,
  className,
}: {
  graphId: string
  versions: readonly number[]
  /** Drawn before the controls (the detail page's row name). */
  label?: ReactNode
  /** Padding of the controls' row and the results under it. */
  className?: string
}) {
  const api = useApi()
  const client = useQueryClient()
  const [version, setVersion] = useState<number>(versions[0] ?? 1)
  const [file, setFile] = useState<ExportFile>("graph")
  const [open, setOpen] = useState(false)

  const exported = useExport({ graphId, version, file, enabled: open })
  const save = useMutation({
    mutationFn: async () => {
      const text = await client.fetchQuery(exportQuery({ api, graphId, version, file }))

      downloadText({
        filename: `${graphId}@${version}.${file}.yaml`,
        text,
        type: "application/yaml",
      })
    },
  })
  const error = open ? exported.error : save.error

  return (
    <section data-testid="export-panel" className={cn("flex flex-col gap-3", className)}>
      <div className="flex flex-wrap items-center gap-3">
        {label}
        {versions.length > 1 ? (
          <OptionSelect
            aria-label="Export version"
            size="sm"
            className="w-[180px] text-sm"
            value={String(version)}
            options={versions.map((v) => ({ value: String(v), label: `Version ${v}` }))}
            onValueChange={(next) => {
              save.reset()
              setVersion(Number(next))
            }}
          />
        ) : null}
        <OptionSelect
          aria-label="Export file"
          size="sm"
          className="w-[150px] font-mono text-xs"
          value={file}
          options={[
            { value: "graph", label: "graph.yaml" },
            { value: "tests", label: "tests.yaml" },
          ]}
          onValueChange={(next) => {
            if (!isOneOf(EXPORT_FILES, next)) return

            save.reset()
            setFile(next)
          }}
        />
        <span className="flex-1" />
        <Button variant="ghost" size="sm" onClick={() => setOpen(!open)}>
          {open ? "Hide YAML" : "View YAML"}
        </Button>
        <Button variant="outline" size="sm" onClick={() => save.mutate()} disabled={save.isPending}>
          Download
        </Button>
      </div>
      <div className="flex flex-col gap-3 empty:hidden">
        {error ? <ExportError error={error} file={file} version={version} /> : null}
        {open && exported.isPending ? (
          <p className="text-sm leading-sm text-text-tertiary">Exporting…</p>
        ) : null}
        {open && exported.data !== undefined ? (
          <pre
            className="max-h-[480px] overflow-auto rounded-md border border-border bg-gray-25 p-3 font-mono text-xs leading-xs text-gray-800"
            data-testid="export-yaml"
          >
            {exported.data}
          </pre>
        ) : null}
      </div>
    </section>
  )
}

/** A missing tests.yaml means the version has no scenarios; anything else is a failure. */
function ExportError({
  error,
  file,
  version,
}: {
  error: Error
  file: ExportFile
  version: number
}) {
  if (isApiError(error) && error.isNotFound && file === "tests")
    return (
      <p className="text-sm leading-sm text-text-tertiary">
        Version {version} has no scenarios, so there is no tests.yaml.
      </p>
    )

  return <ErrorAlert error={error} title="Could not export" />
}
