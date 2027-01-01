/** The words the test forms pick from and show: choice rows, statuses, times, entry kinds. */
/** One option of a picker: the stored value and, when it differs, what the author sees. */
export interface Choice {
  value: string
  label?: string
}

/** Plain names for traversal statuses (no codes shown). */
export const STATUS_CHOICES: Choice[] = [
  { value: "AWAITING_INPUT", label: "Waiting for the customer to answer" },
  { value: "WAITING_EVENT", label: "Waiting for a system update" },
  { value: "WAITING_TIMER", label: "Waiting for time to pass" },
  { value: "WAITING_HUMAN", label: "With a person from the team" },
  { value: "RUNNING", label: "Still working" },
  { value: "COMPLETED", label: "Finished" },
  { value: "FAILED", label: "Stopped with a problem" },
  { value: "CANCELLED", label: "Cancelled" },
]

/** How long "Time passes" lasts, as choices; anything else is "Other…". */
export const TIME_CHOICES: Choice[] = [
  { value: "5m", label: "5 minutes" },
  { value: "15m", label: "15 minutes" },
  { value: "30m", label: "30 minutes" },
  { value: "1h", label: "1 hour" },
  { value: "2h", label: "2 hours" },
  { value: "6h", label: "6 hours" },
  { value: "1d", label: "1 day" },
  { value: "2d", label: "2 days" },
  { value: "7d", label: "7 days" },
]
