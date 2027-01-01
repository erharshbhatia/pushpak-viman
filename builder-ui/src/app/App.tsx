import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { useState } from "react"
import { RouterProvider } from "react-router-dom"

import { ApiProvider } from "@/shared/api/builder/api-context"
import { isApiError } from "@/shared/api/builder/errors"

import { createAppRouter } from "./router"

function retry(failures: number, error: unknown): boolean {
  // A problem answer (4xx) will not change on retry; a network blip or 5xx might.
  if (isApiError(error) && error.status >= 400 && error.status < 500) return false

  return failures < 2
}

export function App() {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry, refetchOnWindowFocus: false } } }),
  )
  const [router] = useState(createAppRouter)

  return (
    <ApiProvider>
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </ApiProvider>
  )
}
