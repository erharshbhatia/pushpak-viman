import { randomUuid } from "@/shared/lib/random-uuid"

/** A new test user key (`tester-` and 8 hex digits): the customer a test chat sends as `user_key`. */
export function randomUserKey(random: () => string = randomUuid): string {
  return `tester-${random().replace(/-/g, "").slice(0, 8)}`
}
