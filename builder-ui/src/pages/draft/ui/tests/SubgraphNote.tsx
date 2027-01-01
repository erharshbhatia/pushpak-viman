import { note } from "@/features/check-run"

/**
 * A subgraph has no traversal of its own: its scenarios start a root graph that pins it, with
 * this graph's nodes named by frame path, or set its inputs directly (`input:`, shown as JSON).
 */
export function SubgraphNote({ graphId }: { graphId: string }) {
  return (
    <div className={note.brand} role="note" data-testid="subgraph-scenarios-note">
      <strong className="font-semibold text-text">This is a reusable part.</strong> A test either
      starts a workflow that uses it (start the conversation the way that workflow starts, and name
      this part&apos;s steps as <code className="font-mono text-xs">{graphId}/step</code>), or sets
      its inputs directly in Starting inputs. Direct tests start this part automatically before
      replaying the script.
    </div>
  )
}
