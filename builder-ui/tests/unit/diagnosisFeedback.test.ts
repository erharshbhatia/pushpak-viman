// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest"

import {
  diagnosisSavedMessage,
  focusDiagnosisConfirmation,
} from "@/features/check-run/model/diagnosis/feedback"

describe("saved diagnosis focus", () => {
  it("distinguishes removed checks from typed expectation updates", () => {
    expect(diagnosisSavedMessage(true)).toBe("Check removed. Run the test again to check it.")
    expect(diagnosisSavedMessage(false)).toBe("Expectation saved. Run the test again to check it.")
  })
  it("focuses and scrolls the confirmation on mount and after a refetch remount", () => {
    for (let mount = 0; mount < 2; mount++) {
      const element = document.createElement("p")
      const focus = vi.spyOn(element, "focus")
      // jsdom has no layout, so it leaves scrollIntoView out.
      const scrollIntoView = vi.fn()

      element.scrollIntoView = scrollIntoView
      focusDiagnosisConfirmation(element)
      expect(focus).toHaveBeenCalledWith({ preventScroll: true })
      expect(scrollIntoView).toHaveBeenCalledWith({ block: "center" })
      focusDiagnosisConfirmation(null)
      expect(focus).toHaveBeenCalledTimes(1)
    }
  })
})
