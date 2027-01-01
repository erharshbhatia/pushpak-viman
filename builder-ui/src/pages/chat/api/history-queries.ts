/**
 * Stored and saved chats as server state. The list and an open chat are read again while the page
 * shows them, so a chat that goes on elsewhere stays up to date.
 */
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query"

import { isApiError } from "@/shared/api/builder/errors"
import { unwrap } from "@/shared/api/builder/http"

import type { ConversationQuery, SaveRequest } from "./chat"
import { useChatApi } from "./chat-api"

const LIST_REFRESH_MS = 15_000
const CHAT_REFRESH_MS = 5_000

const keys = {
  conversations: ["chat", "conversations"] as const,
  list: (query: ConversationQuery) => ["chat", "conversations", "list", query] as const,
  conversation: (id: string) => ["chat", "conversations", "one", id] as const,
  savedChats: ["chat", "saved"] as const,
  savedChat: (id: string) => ["chat", "saved", id] as const,
  shared: (token: string) => ["chat", "shared", token] as const,
}

/** Whether a read failed because there is nothing there (deleted, or never was). */
export function isMissing(error: unknown): boolean {
  return isApiError(error) && (error.status === 404 || error.status === 422)
}

/** A page of stored chats; the page shown stays while the next one loads. */
export function useConversations(query: ConversationQuery) {
  const api = useChatApi()

  return useQuery({
    queryKey: keys.list(query),
    queryFn: () => unwrap(api.conversations(query)),
    placeholderData: keepPreviousData,
    refetchInterval: LIST_REFRESH_MS,
  })
}

/** One stored chat with its transcript, read again until it closes. */
export function useConversation(id: string) {
  const api = useChatApi()

  return useQuery({
    queryKey: keys.conversation(id),
    queryFn: () => unwrap(api.conversation(id)),
    refetchInterval: ({ state }) =>
      state.data && state.data.conversation.status !== "closed" ? CHAT_REFRESH_MS : false,
  })
}

export function useSavedChats() {
  const api = useChatApi()

  return useQuery({ queryKey: keys.savedChats, queryFn: () => unwrap(api.savedChats()) })
}

/** A saved chat's transcript, up to its last save. */
export function useSavedChat(id: string) {
  const api = useChatApi()

  return useQuery({ queryKey: keys.savedChat(id), queryFn: () => unwrap(api.savedChat(id)) })
}

export function useSharedChat(token: string) {
  const api = useChatApi()

  return useQuery({ queryKey: keys.shared(token), queryFn: () => unwrap(api.sharedChat(token)) })
}

/** Everything that says whether, and under what name, a chat is saved. */
function refreshSaved(client: QueryClient): void {
  void client.invalidateQueries({ queryKey: keys.savedChats })
  void client.invalidateQueries({ queryKey: keys.conversations })
}

/** Save a chat, or move a saved one on to its latest message (its link stays). */
export function useSaveChat() {
  const api = useChatApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: (request: SaveRequest) => unwrap(api.saveChat(request)),
    onSuccess: () => refreshSaved(client),
  })
}

export function useRenameSavedChat() {
  const api = useChatApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) =>
      unwrap(api.renameSavedChat(id, name)),
    onSuccess: () => refreshSaved(client),
  })
}

/** Delete a saved chat: its link stops working, the chat itself stays in Conversations. */
export function useDeleteSavedChat() {
  const api = useChatApi()
  const client = useQueryClient()

  return useMutation({
    mutationFn: (id: string) => unwrap(api.deleteSavedChat(id)),
    onSuccess: (_, id) => {
      client.removeQueries({ queryKey: keys.savedChat(id) })
      void client.invalidateQueries({ queryKey: keys.savedChats, exact: true })
      void client.invalidateQueries({ queryKey: keys.conversations })
    },
  })
}
