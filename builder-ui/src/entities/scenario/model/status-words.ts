/** What a conversation is doing, by traversal status, as a sentence part ("the bot should be …"). */
export const STATUS_WORDS = {
  AWAITING_INPUT: "waiting for the customer to answer",
  WAITING_EVENT: "waiting for a system update",
  WAITING_TIMER: "waiting for time to pass",
  WAITING_HUMAN: "with a person from the team",
  RUNNING: "still working",
  COMPLETED: "finished",
  FAILED: "stopped with a problem",
  CANCELLED: "cancelled",
} satisfies Record<string, string>
