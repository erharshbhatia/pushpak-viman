/**
 * The editor environment for the component tree: catalog, working document, the node being
 * edited, its diagnostics, and the live checkers. The node editor panel provides it once
 * (`ui/editors/env.tsx`), so every widget can reach it without prop chains.
 */
import { createContext, useContext } from "react"

import type { EditorEnv } from "./types"

/** The edited node's environment; `EditorEnvProvider` (`ui/editors/env.tsx`) provides it. */
export const EnvContext = createContext<EditorEnv | null>(null)

/** The edited node's environment; throws outside an EditorEnvProvider. */
export function useEditorEnv(): EditorEnv {
  const env = useContext(EnvContext)

  if (!env) throw new Error("useEditorEnv() outside <EditorEnvProvider>")

  return env
}
