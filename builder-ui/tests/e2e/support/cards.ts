/**
 * The card mode for specs that read what a detailed story card says (its message, buttons,
 * condition rows and chip notes): compact cards are the default, and "Detailed
 * cards" is a per-viewer choice kept in local storage.
 */
import type { Page } from "@playwright/test"

/** Open every page of this test with detailed story cards. */
export async function useDetailedCards(page: Page): Promise<void> {
  await page.addInitScript(() => {
    try {
      window.localStorage.setItem("builder.canvas.detailedCards", "1")
    } catch {
      // Storage blocked: the test sees compact cards and says so by failing.
    }
  })
}
