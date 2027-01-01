/**
 * `/live-chat/new`: a full-height chat as a customer sees it, with the live workflows over
 * `/v1/chat`. First who it runs as, then the chat (the test chat's own loop, `useChatSession`),
 * with an optional trace, a download, and Save & share.
 */
import { useState, type FormEvent } from "react"

import { usePreviewOptions } from "@/entities/scenario"
import { ORCHESTRATOR } from "@/shared/config/chat-target"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import { Loading } from "@/shared/ui/loading"

import { useChatApi } from "../../api/chat-api"
import { orchestratorTransport } from "../../api/transport"
import { randomUserKey } from "../../lib/user-key"
import { liveCustomers, NEW_CUSTOMER } from "../../model/history/customers"
import { card, note } from "../chat-look"
import { CustomerPicker } from "../CustomerPicker"
import { ChatScreen } from "./ChatScreen"
import { WebChat, type ChatAs } from "./WebChat"

export function NewLiveChatPage() {
  useSidebarRail()

  const api = useChatApi()
  const [transport] = useState(() => orchestratorTransport(ORCHESTRATOR, { chat: api }))
  const [as, setAs] = useState<ChatAs | null>(null)

  return as ? (
    <WebChat key={as.userKey} transport={transport} as={as} onChangeCustomer={() => setAs(null)} />
  ) : (
    <ChatScreen title="New chat" facts="Choose who the chat runs as">
      <WhoChats onStart={setAs} />
    </ChatScreen>
  )
}

/** The demo customers to chat as, and someone new. */
function WhoChats({ onStart }: { onStart: (as: ChatAs) => void }) {
  const options = usePreviewOptions()
  const customers = liveCustomers(options.data)
  const [picked, setPicked] = useState<string | null>(null)
  const key = picked ?? customers[0]?.key ?? ""

  if (options.isPending) return <Loading label="Loading the customers" />

  const submit = (event: FormEvent) => {
    event.preventDefault()

    const customer = customers.find((c) => c.key === key)

    onStart(
      customer
        ? { name: customer.name, userKey: customer.userKey }
        : { name: NEW_CUSTOMER, userKey: randomUserKey() },
    )
  }

  return (
    <form
      onSubmit={submit}
      aria-label="Who the chat runs as"
      className={cn(card, "m-auto flex w-full max-w-[560px] flex-col gap-4 p-6")}
    >
      <h2 className="text-lg leading-[26px] font-semibold text-text">Who is chatting?</h2>
      <CustomerPicker
        label="Customer"
        customers={customers}
        value={key}
        onChange={setPicked}
        other={`${NEW_CUSTOMER}, with nothing on record`}
      />
      <p className={note.warning}>
        The live workflows answer, with the connections this server is set up with. Actions are
        real. A chat this customer still has open is closed.
      </p>
      <p>
        <Button type="submit">Start chat</Button>
      </p>
    </form>
  )
}
