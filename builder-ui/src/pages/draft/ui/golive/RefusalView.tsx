import { Diagnostics } from "@/entities/flow"
import { explain } from "@/entities/release"
import { HelpLink, helpRef } from "@/features/help"
import { isApiError } from "@/shared/api/builder/errors"

/** A failed builder call explained: the plain-language meaning, what to do, the API's detail and diagnostics. */
export function RefusalView({ error, title }: { error: unknown; title: string }) {
  if (!isApiError(error)) {
    return (
      <div className={box} role="alert">
        {title}: {error instanceof Error ? error.message : String(error)}
      </div>
    )
  }

  const why = explain(error.code)

  return (
    <div className={box} role="alert" data-testid="refusal" data-code={error.code}>
      <p className="m-0">
        <strong className="font-semibold">
          {title}: {why.title}
        </strong>{" "}
        <span className="text-text-tertiary">
          ({error.status || "no response"} {error.code})
        </span>{" "}
        <HelpLink to={helpRef.refusal(error.code)} label={`refusal ${error.code}`} />
      </p>
      <p className="m-0 text-text">{why.meaning}</p>
      <p className="m-0 text-text-secondary">{why.action}</p>
      <p className="m-0 font-mono text-xs leading-xs text-danger-text">{error.detail}</p>
      <Diagnostics items={error.diagnostics} />
    </div>
  )
}

/** A refusal: a danger-toned box, the plain words first and the API's own detail last. */
const box =
  "flex flex-col gap-1.5 rounded-lg border border-danger-border bg-danger-bg px-4 py-3 text-sm leading-sm text-danger-text"
