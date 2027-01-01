import type { CSSProperties as Style } from "react"

declare module "react" {
  /** Lets `style` set CSS custom properties (`--sidebar-width`) without a cast. */
  interface CSSProperties {
    [property: `--${string}`]: Style["width"]
  }
}
