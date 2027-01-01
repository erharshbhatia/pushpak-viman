/**
 * Validation findings grouped by node: findings
 * about the workflow as a whole first, then one group per node, headed by the node's name with a
 * button that opens it. Each finding is one plain sentence that names its subject; no codes,
 * paths or ids are shown. Every finding is a link: on a card it opens
 * the card at that field; about the workflow as a whole it opens Settings. Group headings
 * count things to fix and suggestions apart, with the verdict's words.
 */
import type { ReactNode } from "react"

import {
  countWords,
  findingCounts,
  groupByNode,
  nodeFieldPath,
  type FindingWords,
  type NodeNames,
  PlainDiagnostic,
} from "@/entities/flow"
import type { Diagnostic } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import { textKeys } from "@/shared/lib/text-keys"

/** Findings about these sections open Settings. */
const SETTINGS_PATH = /^(intents|graph|defaults|params|context|types|responses|prompts|policies)/

/** The findings of one validation run, grouped by node. */
export function ValidationList({
  diagnostics,
  onOpenNode,
  onOpenSettings,
  names,
  words,
  renderFix,
}: {
  diagnostics: readonly Diagnostic[]
  /** Opens a node's panel, at the field the finding is about when there is one. */
  onOpenNode: (nodeId: string, field?: readonly (string | number)[]) => void
  /** Opens Settings, for findings about the workflow as a whole. */
  onOpenSettings?: () => void
  /** Node id → name (`entities/flow/model/node-names.ts`). */
  names?: NodeNames
  words?: FindingWords
  /** A one-click fix to show under a finding, when it has one (`TriesFix`). */
  renderFix?: (d: Diagnostic) => ReactNode
}) {
  const groups = groupByNode(diagnostics)

  return (
    <div className="flex flex-col">
      {groups.map((group) => {
        const { node } = group

        return (
          <section
            key={node ?? "(graph)"}
            className="flex flex-col gap-2 border-t border-border px-3.5 py-3 first:border-t-0"
            data-testid={`validation-group-${node ?? "graph"}`}
          >
            <h4 className="flex items-baseline justify-between gap-3 text-sm leading-[18px] font-semibold text-text">
              {node === null ? (
                "The workflow as a whole"
              ) : (
                <button
                  type="button"
                  className="cursor-pointer text-left text-primary hover:underline"
                  onClick={() => onOpenNode(node)}
                >
                  {names?.get(node) ?? "A step"}
                </button>
              )}{" "}
              <span
                className="shrink-0 text-xs leading-xs font-regular text-text-tertiary"
                data-testid="validation-group-count"
              >
                ({countWords(findingCounts(group.items))})
              </span>
            </h4>
            <ul className="flex flex-col gap-2">
              {textKeys(group.items, findingText).map(([key, d]) => {
                const fix = renderFix?.(d)

                return (
                  <li key={key} className="flex flex-col gap-1.5">
                    <Finding
                      d={d}
                      open={openerOf({ node, d, onOpenNode, onOpenSettings })}
                      names={names}
                      words={words}
                    />
                    {fix ? <div className="pl-3.5">{fix}</div> : null}
                  </li>
                )
              })}
            </ul>
          </section>
        )
      })}
    </div>
  )
}

/** A finding's own words, for its list key. */
function findingText(d: Diagnostic): string {
  return `${d.severity} ${d.code} ${d.yaml_path} ${d.message}`
}

interface OpenerOfInput {
  node: string | null
  d: Diagnostic
  onOpenNode: (nodeId: string, field?: readonly (string | number)[]) => void
  onOpenSettings: (() => void) | undefined
}

/** What a finding opens: its card (at the field), Settings, or nothing. */
function openerOf({
  node,
  d,
  onOpenNode,
  onOpenSettings,
}: OpenerOfInput): (() => void) | undefined {
  if (node !== null) return () => onOpenNode(node, nodeFieldPath(d.yaml_path) ?? undefined)

  return onOpenSettings && SETTINGS_PATH.test(d.yaml_path) ? onOpenSettings : undefined
}

function Finding({
  d,
  open,
  names,
  words,
}: {
  d: Diagnostic
  open: (() => void) | undefined
  names?: NodeNames
  words?: FindingWords
}) {
  const sentence = <PlainDiagnostic d={d} names={names} words={words} />

  return (
    <div className="flex items-start gap-2 text-sm leading-[18px] text-text">
      <span
        aria-hidden="true"
        className={cn(
          "mt-1.5 size-1.5 shrink-0 rounded-full",
          d.severity === "error" ? "bg-danger" : "bg-warning",
        )}
      />
      {open ? (
        <button
          type="button"
          className="cursor-pointer text-left hover:text-primary hover:underline"
          data-testid="finding-link"
          data-severity={d.severity}
          onClick={open}
        >
          {sentence}
        </button>
      ) : (
        <span data-severity={d.severity}>{sentence}</span>
      )}
    </div>
  )
}
