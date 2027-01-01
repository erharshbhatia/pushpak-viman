/**
 * A chat with the live workflows over `/v1/chat`: the orchestrator picks the workflow, as it does
 * for a customer. "Chatting as" is the `user_key` sent with every turn; another one starts another
 * customer's conversation.
 */
import { useState, type FormEvent } from "react"
import { Link } from "react-router-dom"

import type { GraphOverview } from "@/shared/api/builder/dto"
import { ORCHESTRATOR } from "@/shared/config/chat-target"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"

import { useChatApi } from "../api/chat-api"
import { orchestratorTransport } from "../api/transport"
import { randomUserKey } from "../lib/user-key"
import { card, link, muted, note } from "./chat-look"
import { ChatPanel } from "./ChatPanel"

/** The longest `user_key` the chat API accepts. */
const MAX_USER_KEY = 254

/** The live chat: who it runs as, then the conversation. */
export function LiveChat({ graphs }: { graphs: readonly GraphOverview[] }) {
  const chat = useChatApi()
  const [transport] = useState(() => orchestratorTransport(ORCHESTRATOR, { chat }))
  const [userKey, setUserKey] = useState(() => randomUserKey())
  const [typed, setTyped] = useState(userKey)
  const next = typed.trim()

  const submit = (event: FormEvent) => {
    event.preventDefault()

    if (next) setUserKey(next)
  }

  return (
    <div className="flex flex-col gap-4" data-testid="live-chat">
      <output className={note.warning}>
        This chat runs the live workflows with the connections this server is set up with. Actions
        are real.
      </output>
      <form
        onSubmit={submit}
        className={cn(card, "flex flex-wrap items-center gap-2.5 px-4 py-3")}
        aria-label="Who the chat runs as"
      >
        <label
          htmlFor="live-chat-user"
          className="text-sm leading-[18px] font-medium text-text-secondary"
        >
          Chatting as
        </label>
        <Input
          id="live-chat-user"
          value={typed}
          maxLength={MAX_USER_KEY}
          autoComplete="off"
          onChange={(e) => setTyped(e.target.value)}
          className="w-[280px]"
        />
        <Button type="submit" variant="outline" disabled={!next || next === userKey}>
          Switch customer
        </Button>
      </form>
      <ChatPanel
        key={userKey}
        transport={transport}
        userKey={userKey}
        graphs={graphs}
        autoOpen
        renderPlaceLine={() => (
          <p className={cn(muted, "border-b border-border px-4 py-2 text-sm leading-sm")}>
            The live workflows answer. See{" "}
            <Link to={routes.live()} className={link}>
              Live workflows
            </Link>{" "}
            for what customers can reach.
          </p>
        )}
      />
    </div>
  )
}
