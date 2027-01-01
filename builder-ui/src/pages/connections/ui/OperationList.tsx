import { CaretRightIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { humanizeId as humanize } from "@/entities/flow"
import type { ConnectionOperation, ToolOut } from "@/shared/api/builder/dto"
import { Button } from "@/shared/ui/button"

import { fieldText, readinessText, repeatText } from "../model/connections"
import { DeveloperDetails } from "./DeveloperDetails"

/** How many rows a list shows before "Show all". */
export const SHOWN_AT_FIRST = 8

/** "Looks up" or "Changes": the first rows, "Show all" for the rest, each row opening on click. */
export function OperationList({
  title,
  operations,
  connectionId,
  tools,
}: {
  title: string
  operations: readonly ConnectionOperation[]
  connectionId: string
  tools: ReadonlyMap<string, ToolOut>
}) {
  const [all, setAll] = useState(false)
  const shown = all ? operations : operations.slice(0, SHOWN_AT_FIRST)

  return (
    <section className="flex min-w-0 flex-1 flex-col px-5 pt-4 pb-3">
      <h3 className="flex items-baseline gap-1.5 pb-2">
        <span className="text-base leading-sm font-semibold text-text">{title}</span>
        <span className="text-sm leading-[18px] text-text-tertiary">{operations.length}</span>
      </h3>
      {operations.length === 0 ? (
        <p className="border-t border-border py-2.5 text-sm leading-sm text-text-tertiary">
          Nothing.
        </p>
      ) : (
        <ul className="flex flex-col">
          {shown.map((op) => (
            <li key={op.name} className="border-t border-border">
              <OperationRow op={op} connectionId={connectionId} tool={tools.get(op.name)} />
            </li>
          ))}
        </ul>
      )}
      {operations.length > SHOWN_AT_FIRST ? (
        <Button variant="link" size="sm" className="mt-2.5 w-fit" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${operations.length}`}
        </Button>
      ) : null}
    </section>
  )
}

/** One operation: its plain title, then what it needs, gives back and can refuse. */
function OperationRow({
  op,
  connectionId,
  tool,
}: {
  op: ConnectionOperation
  connectionId: string
  tool: ToolOut | undefined
}) {
  const inputLabel = (name: string) =>
    tool?.inputs.find((input) => input.name === name)?.title ?? humanize(name)
  const refusals = tool?.business_errors ?? []
  const repeat = repeatText(op)

  return (
    <details className="group/op" data-testid={`op-${connectionId}-${op.name}`}>
      <summary
        title={op.name}
        className="flex cursor-pointer list-none items-center gap-2.5 py-2 outline-none focus-visible:ring-2 focus-visible:ring-blue-100 [&::-webkit-details-marker]:hidden"
      >
        <span className="min-w-0 flex-1 text-sm leading-[20px] text-gray-700 group-open/op:font-medium group-open/op:text-text">
          {tool?.title ?? humanize(op.name)}
        </span>
        {op.ready_here ? null : (
          <span className="shrink-0 rounded-xs bg-subtle px-1.5 text-[11px] leading-4 font-medium text-text-secondary">
            Not available here
          </span>
        )}
        {repeat ? (
          <span className="shrink-0 text-xs leading-xs text-text-tertiary">{repeat}</span>
        ) : null}
        <CaretRightIcon
          aria-hidden="true"
          className="size-3 shrink-0 text-gray-400 transition-transform duration-120 ease-out group-open/op:rotate-90 group-open/op:text-text-secondary"
        />
      </summary>
      <div className="mb-2.5 flex flex-col gap-2.5 rounded-md border border-border bg-gray-25 px-3.5 py-3">
        {tool?.description ? (
          <p className="text-sm leading-[20px] text-gray-700">{tool.description}</p>
        ) : null}
        <dl className="grid grid-cols-[120px_1fr] gap-x-3 gap-y-1.5 text-sm leading-[18px]">
          <dt className="text-xs leading-[18px] font-medium text-text-tertiary">Needs</dt>
          <dd className="text-text">
            {op.inputs.length
              ? op.inputs
                  .map((i) => `${inputLabel(i.name)}${i.required ? "" : " (optional)"}`)
                  .join(", ")
              : "Nothing"}
          </dd>
          <dt className="text-xs leading-[18px] font-medium text-text-tertiary">Gives back</dt>
          <dd className="text-text">{op.output ? "A record" : "Only whether it worked"}</dd>
          {refusals.length > 0 ? (
            <>
              <dt className="text-xs leading-[18px] font-medium text-text-tertiary">
                Can refuse because
              </dt>
              <dd className="text-text">
                {refusals
                  .map((code) => tool?.business_error_labels?.[code] ?? humanize(code))
                  .join("; ")}
              </dd>
            </>
          ) : null}
        </dl>
        <DeveloperDetails className="text-xs leading-xs">
          <dl className="grid grid-cols-[120px_1fr] gap-x-3 gap-y-1">
            <dt>Name · class</dt>
            <dd>
              <code>{op.name}</code> · {op.op_class}
            </dd>
            <dt>Inputs · output</dt>
            <dd>
              {op.inputs.length ? op.inputs.map(fieldText).join(", ") : "none"} →{" "}
              {op.output ?? "none"}
            </dd>
            <dt>Ready in</dt>
            <dd>{readinessText(op)}</dd>
            <dt>Freshness · timeout</dt>
            <dd>
              {op.freshness} · {op.timeout_s} s
            </dd>
            <dt>Error codes</dt>
            <dd>{op.error_codes.length ? op.error_codes.join(", ") : "none declared"}</dd>
          </dl>
        </DeveloperDetails>
      </div>
    </details>
  )
}
