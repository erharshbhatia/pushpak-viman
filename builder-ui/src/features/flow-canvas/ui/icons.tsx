import { lookup } from "@/shared/lib/guards"

/** Small line icons, one per kind of step (24×24, stroke = currentColor). */
const PATHS = {
  talk: "M4 5h16v10H10l-5 4v-4H4z",
  ask: "M4 5h16v10H10l-5 4v-4H4zM10 8.2a2 2 0 1 1 2.6 1.9c-.4.2-.6.5-.6.9M12 12.6v.1",
  lookup: "M10.5 4a6.5 6.5 0 1 1 0 13a6.5 6.5 0 1 1 0-13M15.5 15.5 20 20",
  act: "M13 3 5 14h6l-1 7 8-11h-6z",
  set: "M6 9h12M6 15h12",
  decide: "M3 12h6l4-6h7M9 12l4 6h7M17 3l3 3-3 3M17 15l3 3-3 3",
  wait: "M12 4a8 8 0 1 1 0 16a8 8 0 1 1 0-16M12 8v4l3 2",
  ai: "M12 3l2 5.5L19.5 10 14 12l-2 6-2-6-5.5-2L10 8.5z",
  reuse: "M8 8h11v11H8zM5 16V5h11",
  finish: "M6 21V4h11l-2.5 4L17 12H6",
  fail: "M7 7l10 10M17 7 7 17",
  person: "M12 4a4 4 0 1 1 0 8a4 4 0 1 1 0-8M4.5 20c1-4 4-5.5 7.5-5.5s6.5 1.5 7.5 5.5",
  jump: "M5 12h13M13 7l5 5-5 5",
} satisfies Record<string, string>

interface IconKeyInput {
  type: string
  group: string
  kind: string
}

/** The icon a step shows, from its type, its group and its drawn kind. */
export function iconKey({ type, group, kind }: IconKeyInput): string {
  if (kind === "jump") return "jump"

  if (type === "SET") return "set"

  if (type === "FAIL") return "fail"

  if (group !== "talk") return group

  return type === "RESPOND" || type === "INFORM" ? "talk" : "ask"
}

/** One step kind's line icon, decorative (`aria-hidden`); an unknown name draws "act". */
export function Icon({ name, size = 24 }: { name: string; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d={lookup(PATHS, name) ?? PATHS.act} />
    </svg>
  )
}
