import { Skeleton } from "@/shared/ui/skeleton"

/** Widths for the three tiles: the label bar, then the value bar. */
const TILE_BARS = [
  { label: 80, value: 120 },
  { label: 96, value: 180 },
  { label: 120, value: 90 },
] as const
const ROW_OPACITY = [1, 0.8, 0.6, 0.4] as const

/**
 * Page skeleton: three tiles and a table of grey bars fading towards the bottom. A page
 * shows it while it loads.
 */
export function PageSkeleton({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex flex-col gap-4" aria-busy="true" aria-label={label}>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {TILE_BARS.map((tile) => (
          <div
            key={tile.label}
            className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-5"
          >
            <Skeleton className="h-2.5" style={{ width: tile.label }} />
            <Skeleton className="h-6 rounded-sm" style={{ width: tile.value }} />
          </div>
        ))}
      </div>
      <div className="overflow-hidden rounded-lg border border-border bg-surface">
        <div className="flex h-14 items-center gap-2.5 border-b border-border px-5">
          <Skeleton className="h-8 w-30 rounded-md" />
          <Skeleton className="h-8 w-30 rounded-md" />
          <Skeleton className="h-8 w-30 rounded-md" />
          <span className="flex-1" />
          <Skeleton className="h-8 w-60 rounded-md" />
        </div>
        {ROW_OPACITY.map((opacity, row) => (
          <div
            key={opacity}
            className="flex h-row items-center gap-8 border-b border-border px-5 last:border-b-0"
            style={{ opacity }}
          >
            <Skeleton className="h-2.5 w-[70px]" />
            <Skeleton className="h-2.5 w-[90px]" />
            <Skeleton className="h-2.5" style={{ width: 160 + row * 20 }} />
            <Skeleton className="h-2.5 w-[60px]" />
            <Skeleton className="h-[18px] w-[72px] rounded-full" />
          </div>
        ))}
      </div>
    </div>
  )
}
