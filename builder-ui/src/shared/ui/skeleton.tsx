import { cn } from "@/shared/lib/cn"

/** Loading bars: flat grey blocks (10px text lines, 24px values) that pulse gently. */
function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      className={cn("animate-pulse rounded-xs bg-gray-100 motion-reduce:animate-none", className)}
      {...props}
    />
  )
}

export { Skeleton }
