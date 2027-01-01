/** The builder client for the component tree (a context, so tests and stories can inject one). */
import { createContext, useContext, useMemo, type ReactNode } from "react"

import { createBrowserApi, type BuilderApi } from "@/shared/api/builder/client"

const ApiContext = createContext<BuilderApi | null>(null)

/** Hands the builder client to the tree: `api` when given, else one shared browser client. */
export function ApiProvider({ api, children }: { api?: BuilderApi; children: ReactNode }) {
  // The injected client, else the one shared browser client: the same object every render.
  const value = useMemo(() => api ?? defaultApi(), [api])

  return <ApiContext.Provider value={value}>{children}</ApiContext.Provider>
}

let shared: BuilderApi | null = null

function defaultApi(): BuilderApi {
  shared ??= createBrowserApi(import.meta.env.VITE_BUILDER_API_BASE)

  return shared
}

/** The builder client; throws outside an `ApiProvider`. */
export function useApi(): BuilderApi {
  const api = useContext(ApiContext)

  if (!api) throw new Error("useApi() outside <ApiProvider>")

  return api
}

/** The client, or null outside a provider (widgets that unit tests render without one). */
export function useOptionalApi(): BuilderApi | null {
  return useContext(ApiContext)
}
