/**
 * Specs that need a real answer from Gemini. The browser suite runs without a key (the throwaway
 * backend then has a placeholder one and calls nothing), so these are skipped with their reason;
 * `GOOGLE_API_KEY` in the environment of both the backend and the suite runs them.
 *
 * `npx playwright test --grep @gemini --list` lists them.
 */
import { test } from "@playwright/test"

/** The tag every such test carries. */
export const GEMINI = { tag: "@gemini" }

/** Skip the test when no key is set; `what` says what the model is asked for. */
export function needsGemini(what: string): void {
  test.skip(!process.env.GOOGLE_API_KEY, `needs a real Gemini reply (${what}); set GOOGLE_API_KEY`)
}
