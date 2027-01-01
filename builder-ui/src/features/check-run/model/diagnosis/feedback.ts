/** The confirmation after a check is updated or removed from a diagnosis card. */
export function diagnosisSavedMessage(removed: boolean) {
  return `${removed ? "Check removed" : "Expectation saved"}. Run the test again to check it.`
}

/** A ref that moves the focus to the confirmation and scrolls it into view. */
export function focusDiagnosisConfirmation(element: HTMLElement | null) {
  if (!element) return

  element.focus({ preventScroll: true })
  element.scrollIntoView({ block: "center" })
}
