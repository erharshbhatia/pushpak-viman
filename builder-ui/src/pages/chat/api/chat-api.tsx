/** The chat client the page uses: one shared `/v1/chat` client. */
import { createChatApi, type ChatApi } from "./chat"

let shared: ChatApi | null = null

/** The shared `/v1/chat` client, made on first use. */
export function useChatApi(): ChatApi {
  shared ??= createChatApi()

  return shared
}
