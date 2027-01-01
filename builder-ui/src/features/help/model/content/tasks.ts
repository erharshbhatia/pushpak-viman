/**
 * Task-first guides: what an author does, in the order they do it —
 * build, try, test, go live, undo — in plain words, before the reference topics. The screens'
 * "?" on the test chat, the tests, the Go live tab, the versions and the Live page land here.
 * Engine-generic: no tenant or workflow words.
 */
import { entry, list, note, ordered, p, type HelpTopic } from "../types"

/** The "Build, try, test, go live" topic: the task-first guides. */
export const TASKS_TOPIC: HelpTopic = {
  id: "tasks",
  group: "Start here",
  title: "Build, try, test, go live",
  summary:
    "The four things you do with a workflow, in order: build it, try it in a test chat, save the chat as a test, and go live — and how to undo a release.",
  entries: [
    entry({
      anchor: "build",
      title: "Build your first workflow",
      blocks: [
        ordered(
          "On the **Workflows** page press **+ New workflow**, give it a name, and say who starts it: customers, or other workflows (a reusable part).",
          "In **Settings**, say what the customer wants and what customers might say (in each language they use), and whether it shows on the main menu.",
          "On the canvas, drag cards from the library: ask the customer something, look something up, do an action in a system, reply, finish.",
          "Join the cards with lines. Each line is a way out of a card (for example the customer said yes, or the system said there is already an open request).",
          "Press **Save draft** often. Nobody else sees your changes until they go live.",
        ),
        note(
          "Press **Check for problems** to find what is missing. Each problem names the card; click it to open that card.",
        ),
      ],
      extra: { keywords: ["new", "create", "start", "first", "build", "canvas", "draft"] },
    }),
    entry({
      anchor: "try",
      title: "Try it in a test chat",
      blocks: [
        p(
          "Press **Test chat** on your draft. The setup automatically uses backend APIs when the server supports this workflow’s connections; otherwise it uses simulated systems. Read the notice and press **Start the test chat**. Backend tests never start automatically. OTP requests can send a real code after permission in the workflow. Nothing is published or activated.",
        ),
        list(
          "If **Test customer** is shown, pick a described person (“customer whose instance can be restarted”). Tick **Show all customers** to see the ones made for other workflows. Backend tests create a test customer identifier automatically; enter any required mobile number in the conversation.",
          "**Customer opens with**: the customer starts with one of the workflow’s example phrases, or just says hello.",
          "Type as the customer, or tap the buttons the bot offers.",
          "In a mock preview, use **Send a system update** to simulate a reply from a system.",
          "In a mock preview, press **Jump ahead** (5 minutes, 1 hour, 1 day) to reach a timeout. Connected tests use real time and backend replies.",
          "The line above the chat says where the conversation is now: waiting for the customer, waiting for a system update, or finished. Its link opens that card on the canvas.",
        ),
        p(
          "If something breaks, the chat says where it stopped and why, with a link that opens the card on the canvas. Fix it and save. A mock preview can **Replay this chat on the new version**. Connected tests must be restarted manually; they cannot replay OTP actions or be saved as automated tests.",
        ),
      ],
      extra: {
        keywords: ["preview", "chat", "try", "simulate", "event", "clock", "replay", "test chat"],
      },
    }),
    entry({
      anchor: "test",
      title: "Save it as a test, and run the tests",
      blocks: [
        ordered(
          "When a mock preview went the way you wanted, press **Save as test** and give it a name. Connected tests do not offer this action.",
          "The builder writes the test for you: the customer, how the chat started, every turn, update and time jump, and how it should end.",
          "The **Tests** tab opens with the new test. Press **Run tests**: every test runs again on your saved changes.",
          "A test that did not pass shows the conversation with the part that went differently highlighted, a sentence saying what was expected, and **Open … on the canvas**.",
        ),
        note(
          "Make one test per case you care about, for example a customer whose request can be done and one whose request is refused.",
        ),
      ],
      extra: {
        keywords: [
          "test",
          "tests",
          "scenario",
          "check",
          "save as test",
          "run tests",
          "failed",
          "report",
        ],
      },
    }),
    entry({
      anchor: "golive",
      title: "Go live",
      blocks: [
        ordered(
          "Open the **Go live** tab of the draft.",
          "The checklist shows whether it works in tests, whether there are problems, and what changes compared with the live version.",
          "Write a short note saying what changed. It shows in the version history.",
          "Press **Go live…**, read who will get the new version, and confirm. Customers already in a conversation finish on the version they started.",
        ),
        p(
          "A reusable part (a piece other workflows use) is not live by itself: **Make available to other workflows** saves a version they can use.",
        ),
        p(
          "**Save as a ready version (not live)** keeps the version without changing what customers get.",
        ),
      ],
      extra: {
        keywords: ["go live", "publish", "activate", "release", "launch", "make live", "ship"],
      },
    }),
    entry({
      anchor: "undo",
      title: "Undo a release",
      blocks: [
        p(
          "On the workflow’s page, the versions are listed as **Live**, **Ready, not live**, **Previous** and **Draft**, with dates, who did it and the change notes.",
        ),
        list(
          "**Undo go-live** makes the version that was live before live again, after you confirm.",
          "**Make live…** on any earlier or ready version does the same for that version.",
          "**Retire…** removes a version for good. A reusable part’s version that live workflows use shows a warning first.",
          "**Take offline…** stops offering the workflow to new customers without replacing it, after you confirm. Conversations already running finish on their version; nothing is deleted, and **Make live…** brings it back.",
        ),
      ],
      extra: {
        keywords: [
          "undo",
          "roll back",
          "rollback",
          "revert",
          "previous version",
          "retire",
          "offline",
        ],
      },
    }),
  ],
}
