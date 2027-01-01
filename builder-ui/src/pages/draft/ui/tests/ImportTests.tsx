/**
 * "Import tests" on the Tests tab: tests from a file or pasted text are added to the draft's
 * tests (nothing is replaced), then saved with the rest. Check them before running.
 */
import { useState } from "react"

import { card, hint } from "@/features/check-run"
import { cn } from "@/shared/lib/cn"
import type { JsonValue } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Textarea } from "@/shared/ui/textarea"

import { addTests, parseTests } from "../../model/tests/tests-import"

/** Adds tests from a file or pasted text to the draft's tests. */
export function ImportTests({
  scenarios,
  onImport,
}: {
  scenarios: readonly JsonValue[]
  onImport: (next: JsonValue[], added: number) => void
}) {
  const [text, setText] = useState("")
  const [error, setError] = useState<string | null>(null)
  const take = (source: string) => {
    const result = parseTests(source)

    if (!result.ok) return setError(result.error)

    setError(null)
    setText("")
    onImport(addTests({ existing: scenarios, incoming: result.scenarios }), result.scenarios.length)
  }

  return (
    <details className={cn(card, "import-tests block px-4 py-3.5")} data-testid="import-tests" open>
      <summary className="cursor-pointer list-none text-base leading-5 font-semibold text-text [&::-webkit-details-marker]:hidden">
        Import tests
      </summary>
      <p className={cn(hint, "mt-2.5")}>
        A <code className="font-mono">tests.yaml</code> (as “Export” downloads it) or the tests as
        JSON. They are added to your tests; none are replaced, and a name already used gets a new
        one. Save to keep them.
      </p>
      <Textarea
        className="mt-2.5 min-h-0 font-mono text-xs font-regular"
        rows={6}
        value={text}
        spellCheck={false}
        aria-label="Tests to import"
        onChange={(e) => {
          setText(e.target.value)
          setError(null)
        }}
      />
      <div className="mt-2.5 flex flex-wrap items-center gap-2">
        <input
          type="file"
          className="rounded-none border-0 bg-transparent p-0 text-sm text-text-secondary file:mr-2 file:h-8 file:cursor-pointer file:rounded-md file:border file:border-border-strong file:bg-surface file:px-3 file:text-sm file:font-medium file:text-text hover:file:bg-subtle"
          accept=".yaml,.yml,.json,application/json,application/yaml,text/yaml"
          aria-label="Tests file"
          onChange={(e) => {
            const file = e.target.files?.[0]

            e.target.value = ""

            if (file) void file.text().then(take)
          }}
        />
        <Button size="sm" disabled={!text.trim()} onClick={() => take(text)}>
          Add these tests
        </Button>
      </div>
      {error && (
        <p className="m-0 mt-2 text-xs leading-xs text-danger-text" role="alert">
          {error}
        </p>
      )}
    </details>
  )
}
