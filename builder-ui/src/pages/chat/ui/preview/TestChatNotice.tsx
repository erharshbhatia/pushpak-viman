import { ShieldCheckIcon } from "@phosphor-icons/react"

import type { TestChatMode } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"

import { CONNECTED_NOTICE } from "../../model/test-chat-mode"
import { note } from "../chat-look"

/** The setup explains real effects before the author presses Start. */
export function TestChatNotice({ mode }: { mode: TestChatMode }) {
  return (
    <output
      className={cn(mode === "connected" ? note.warning : note.success, "flex items-center gap-2")}
      data-testid="test-chat-notice"
    >
      <ShieldCheckIcon aria-hidden="true" weight="fill" className="size-4 shrink-0" />
      {mode === "connected"
        ? CONNECTED_NOTICE
        : "This test chat uses simulated systems. Nothing reaches real customers."}
    </output>
  )
}
