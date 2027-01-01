import { cn } from "@/shared/lib/cn"

/**
 * The console's loader: a faint ring with an arc turning on it. It takes its colour from the
 * text around it, scales with `size`, and holds still for reduced motion.
 */
function Loader({
  size = 20,
  label = "Loading",
  className,
}: {
  size?: number
  label?: string
  className?: string
}) {
  return (
    <output
      aria-label={label}
      className={cn("inline-flex text-text-tertiary", className)}
      style={{ width: size, height: size }}
    >
      <span className="size-full animate-spin rounded-full border-2 border-current/20 border-t-current motion-reduce:animate-none" />
    </output>
  )
}

/**
 * A page or panel waiting on its data: the ring and a short plain label. It appears after a
 * brief pause, so a fast load never flashes it.
 */
function Loading({ label = "Loading", className }: { label?: string; className?: string }) {
  return (
    <div
      className={cn(
        "flex flex-1 animate-in items-center justify-center gap-2.5 py-16 text-base leading-[18px] text-text-secondary delay-200 duration-300 fill-mode-backwards fade-in",
        className,
      )}
    >
      <Loader label={label} />
      <span aria-hidden="true">{label}…</span>
    </div>
  )
}

export { Loader, Loading }
