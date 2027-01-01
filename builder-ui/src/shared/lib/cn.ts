import { createCn } from "cn/config"

/**
 * Joins class names and drops the ones a later class overrides (`cn('h-9', 'h-control')` →
 * `h-control`). It must know the token names in app/styles/console.css that Tailwind's defaults
 * lack, or it keeps both classes and the override silently fails. shadcn writes
 * `import { cn } from 'cn'`; components here import this one instead.
 */
export const cn = createCn({
  extend: {
    theme: {
      spacing: ["control-sm", "control", "row-compact", "row", "top-bar"],
      container: ["sidebar-collapsed", "sidebar", "detail-panel", "content"],
      "font-weight": ["regular", "medium", "semibold"],
      leading: ["xs", "sm", "md", "lg", "xl", "2xl"],
      tracking: ["tight", "snug", "normal"],
    },
  },
})
