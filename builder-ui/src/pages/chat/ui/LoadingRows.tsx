/** A table of chats on its way: a few grey rows that fade out downwards. */
import { Skeleton } from "@/shared/ui/skeleton"

import { card } from "./chat-look"

export function LoadingRows({ label }: { label: string }) {
  return (
    <output aria-busy="true" aria-label={label} className={`${card} block`}>
      {[1, 0.8, 0.6, 0.4].map((opacity) => (
        <div
          key={opacity}
          className="flex h-12 items-center gap-6 border-b border-border px-5 last:border-b-0"
          style={{ opacity }}
        >
          <Skeleton className="h-2.5 w-24" />
          <Skeleton className="h-2.5 w-64" />
          <Skeleton className="h-2.5 w-32" />
        </div>
      ))}
    </output>
  )
}
