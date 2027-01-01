import { useMutation } from "@tanstack/react-query"

import { useApi } from "@/shared/api/builder/api-context"
import type { Connection, ConnectionProbe } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import { ErrorDetails } from "@/shared/ui/error-details"

import { probeSummary } from "../model/connections"

/** The result chip's colours by probe status: reachable green, unreachable red, else plain text. */
const PROBE_TONE = {
  reachable: "border-success-border bg-success-bg text-success-text [--dot:var(--color-success)]",
  unreachable: "border-danger-border bg-danger-bg text-danger-text [--dot:var(--color-danger)]",
  not_supported: "",
} satisfies Record<ConnectionProbe["status"], string>

/** "Check it answers": a harmless call to the system's health check, and what came back. */
export function ProbeButton({ connection }: { connection: Connection }) {
  const api = useApi()
  const probe = useMutation({ mutationFn: () => unwrap(api.probeConnection(connection.id)) })

  return (
    <div className="flex flex-wrap items-center justify-end gap-3">
      {probe.data ? <ProbeResult connectionId={connection.id} probe={probe.data} /> : null}
      {probe.isError ? (
        <output className="max-w-[420px] text-xs leading-xs text-danger-text">
          The check failed: <ErrorDetails error={probe.error} />
        </output>
      ) : null}
      <Button
        variant="outline"
        size="sm"
        loading={probe.isPending}
        onClick={() => probe.mutate()}
        data-testid={`probe-${connection.id}`}
        title={
          connection.health_check
            ? "A harmless check that the system answers; nothing is changed"
            : "This system has no such check"
        }
      >
        {probe.isPending ? "Checking…" : "Check it answers"}
      </Button>
    </div>
  )
}

function ProbeResult({ connectionId, probe }: { connectionId: string; probe: ConnectionProbe }) {
  const tone = PROBE_TONE[probe.status]

  if (!tone)
    return (
      <output
        data-testid={`probe-${connectionId}-result`}
        className="max-w-[360px] text-right text-xs leading-xs text-text-tertiary"
      >
        {probeSummary(probe)}
      </output>
    )

  return (
    <output
      data-testid={`probe-${connectionId}-result`}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs leading-xs font-medium before:size-1.5 before:rounded-full before:bg-(--dot)",
        tone,
      )}
    >
      {probeSummary(probe)}
    </output>
  )
}
