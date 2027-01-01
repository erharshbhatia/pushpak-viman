/**
 * Importing a graph document on the New workflow page (for developers): a `graph.yaml`
 * or a version's JSON, pasted or picked, with its `tests.yaml` if it has one. It is parsed
 * here, validated with `POST /validate` before any draft exists, and only then created as a
 * draft (create + save).
 */
import { useId, useState } from "react"
import { useNavigate } from "react-router-dom"

import { withNodeTitles, useNodeVocabulary } from "@/entities/flow"
import { isGraphId } from "@/pages/draft/model/graph/graph-id"
import {
  parseGraphDocument,
  retarget,
  type ImportResult,
} from "@/pages/draft/model/graph/import-document"
import { countBySeverity } from "@/pages/draft/model/graph/session"
import { parseTests, type TestsImport } from "@/pages/draft/model/tests/tests-import"
import type { GraphKind } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import type { JsonValue } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"
import { Textarea } from "@/shared/ui/textarea"

import { useImportDraft, useValidateDocument } from "../api/draft-queries"
import { isGraphKind, useGraphKinds } from "../api/use-graph-kinds"
import { code, hint, label, note, smallLabel } from "./look"

/** A finding's own words, for its list key. */
function diagnosticText(d: { code: string; yaml_path: string; message: string }): string {
  return `${d.code} ${d.yaml_path} ${d.message}`
}

/** A tests.yaml picked beside the document, with what it holds. */
type TestsFile = { name: string; result: TestsImport }

/** The tests that come with the import: a picked tests.yaml's, else the document's own. */
function importedTests(testsFile: TestsFile | null, parsed: ImportResult | null): JsonValue[] {
  if (testsFile?.result.ok) return testsFile.result.scenarios

  return parsed?.ok ? parsed.scenarios : []
}

/** How many tests come with the import, in words. */
function testsCountText(count: number): string {
  if (count === 0)
    return "No tests come with it. Pick its tests.yaml above to bring them, or add tests later."

  return `${count} ${count === 1 ? "test comes" : "tests come"} with it.`
}

const DOCUMENT_TYPES = ".yaml,.yml,.json,application/json,application/yaml,text/yaml"

/** A native file picker drawn as an outline button with the file's name beside it. */
const filePicker = cn(
  "min-w-0 text-xs leading-xs text-text-tertiary",
  "file:mr-2 file:h-8 file:cursor-pointer file:rounded-md file:border file:border-border-strong file:bg-surface file:px-3 file:text-sm file:font-medium file:text-text hover:file:bg-subtle",
)

/** The developer import: paste or pick a document, check it, then create the draft. */
export function ImportForm() {
  const kindId = useId()
  const kinds = useGraphKinds()
  const navigate = useNavigate()
  const validateDocument = useValidateDocument()
  const importDraft = useImportDraft()
  const vocabulary = useNodeVocabulary()
  const [text, setText] = useState("")
  const [parsed, setParsed] = useState<ImportResult | null>(null)
  const [graphId, setGraphId] = useState("")
  const [kind, setKind] = useState<GraphKind | "">("")
  // A tests.yaml picked with the document (an exported version is two files): its tests come too.
  const [testsFile, setTestsFile] = useState<TestsFile | null>(null)
  const tests = importedTests(testsFile, parsed)

  const check = (source: string) => {
    const result = parseGraphDocument(source)

    setParsed(result)
    validateDocument.reset()

    if (!result.ok) return

    setGraphId(result.graphId ?? "")
    setKind(result.kind ?? "")
    validateDocument.mutate(result.document)
  }

  const readDocument = async (file: File) => {
    const content = await file.text()

    setText(content)
    check(content)
  }

  const chosen = kind || kinds[0] || ""
  const ready =
    parsed?.ok === true &&
    validateDocument.isSuccess &&
    isGraphId(graphId) &&
    chosen !== "" &&
    testsFile?.result.ok !== false
  const validation = validateDocument.data
  const counts = validation ? countBySeverity(validation.diagnostics) : null

  return (
    <form
      className="flex flex-col gap-3 p-4"
      data-testid="import"
      onSubmit={(e) => {
        e.preventDefault()

        if (!ready || !parsed.ok || !chosen) return

        importDraft.mutate(
          // Every imported node arrives named: unnamed ones get their cards' names.
          {
            graphId,
            kind: chosen,
            document: withNodeTitles(
              retarget({ document: parsed.document, graphId, kind: chosen }),
              vocabulary,
            ),
            scenarios: tests,
          },
          { onSuccess: () => void navigate(routes.draft(graphId)) },
        )
      }}
    >
      <label className="flex flex-col gap-1.5" htmlFor="import-document">
        <span className={label}>
          A <code className={code}>graph.yaml</code> or a graph document as JSON
        </span>
        <Textarea
          id="import-document"
          className="min-h-0 font-mono text-xs leading-[18px] font-regular"
          rows={10}
          value={text}
          spellCheck={false}
          data-testid="import-text"
          onChange={(e) => {
            setText(e.target.value)
            setParsed(null)
            validateDocument.reset()
          }}
        />
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="file"
          accept={DOCUMENT_TYPES}
          aria-label="Import file"
          className={cn(filePicker, "flex-1")}
          onChange={(e) => {
            const file = e.target.files?.[0]

            if (!file) return

            void readDocument(file)
          }}
        />
        <Button
          variant="outline"
          size="sm"
          onClick={() => check(text)}
          disabled={validateDocument.isPending}
        >
          {validateDocument.isPending ? "Validating…" : "Check document"}
        </Button>
      </div>
      <label className="flex flex-wrap items-center gap-2 text-sm leading-[18px] text-text-secondary">
        <span>
          Its tests (optional): <code className={code}>tests.yaml</code>
        </span>{" "}
        <input
          type="file"
          accept={DOCUMENT_TYPES}
          aria-label="Tests file"
          data-testid="import-tests-file"
          className={filePicker}
          onChange={(e) => {
            const file = e.target.files?.[0]

            if (!file) {
              setTestsFile(null)

              return
            }

            void file
              .text()
              .then((content) => setTestsFile({ name: file.name, result: parseTests(content) }))
          }}
        />
      </label>
      {testsFile && !testsFile.result.ok ? (
        <p className={note.danger}>
          {testsFile.name}: {testsFile.result.error}
        </p>
      ) : null}
      {parsed?.ok ? (
        <p className={hint} data-testid="import-tests-count">
          {testsCountText(tests.length)}
        </p>
      ) : null}
      {parsed && !parsed.ok ? <p className={note.danger}>{parsed.error}</p> : null}
      {validateDocument.isError ? (
        <ErrorAlert error={validateDocument.error} title="Could not validate" />
      ) : null}
      {validation && counts ? (
        <div
          className={cn(
            "flex flex-col gap-1.5 rounded-md border px-3 py-2.5",
            validation.valid
              ? "border-success-border bg-success-bg text-success-text"
              : "border-danger-border bg-danger-bg text-danger-text",
          )}
          data-testid="import-validation"
        >
          <strong className="text-sm leading-[18px] font-semibold">
            {validation.valid ? "✓ Valid" : "✗ Invalid"} for {validation.target}: {counts.errors}{" "}
            errors, {counts.warnings} warnings
          </strong>
          <ul className="flex max-h-64 flex-col gap-1 overflow-y-auto text-xs leading-xs">
            {textKeys(validation.diagnostics.slice(0, 50), diagnosticText).map(([key, d]) => (
              <li
                key={key}
                data-severity={d.severity}
                className={d.severity === "error" ? "text-danger-text" : "text-warning-text"}
              >
                <code className="font-mono">{d.code}</code>{" "}
                <code className="font-mono">{d.yaml_path}</code>: {d.message}
              </li>
            ))}
          </ul>
          {validation.valid ? null : (
            <p className="text-xs leading-xs text-text-secondary">
              A draft may be invalid; you can import it and fix it in the editor.
            </p>
          )}
        </div>
      ) : null}
      {parsed?.ok && validateDocument.isSuccess ? (
        <div className="flex flex-col gap-3">
          <div className="flex items-end gap-2.5">
            <label className="flex min-w-0 flex-1 flex-col gap-1.5" htmlFor="import-graph-id">
              <span className={smallLabel}>Graph id</span>
              <Input
                id="import-graph-id"
                className="font-mono text-xs font-regular"
                value={graphId}
                data-testid="import-graph-id"
                onChange={(e) => setGraphId(e.target.value.trim())}
              />
            </label>
            <label htmlFor={kindId} className="flex w-32 flex-col gap-1.5">
              <span className={smallLabel}>Kind</span>
              <OptionSelect
                id={kindId}
                className="w-full font-regular"
                value={chosen}
                onValueChange={(next) => {
                  if (isGraphKind(next)) setKind(next)
                }}
                options={kinds.map((k) => ({ value: k, label: k }))}
              />
            </label>
          </div>
          <Button className="self-end" type="submit" disabled={!ready || importDraft.isPending}>
            Create draft from document
          </Button>
        </div>
      ) : null}
      {importDraft.isError ? (
        <ErrorAlert error={importDraft.error} title="Could not import" />
      ) : null}
    </form>
  )
}
