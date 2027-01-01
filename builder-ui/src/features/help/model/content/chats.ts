/** The Live web chat and Conversations pages: real chats with the live workflows, kept and shared. */
import { entry, list, note, ordered, p, table, type HelpTopic } from "../types"

export const LIVE_CHAT_TOPIC: HelpTopic = {
  id: "live-chat",
  group: "Try, test and go live",
  title: "Live web chat",
  summary:
    "Chat with the live workflows full screen, as a customer sees them, then save the chat and share it with a view-only link.",
  entries: [
    entry({
      anchor: "start",
      title: "Start a chat",
      blocks: [
        ordered(
          "Press **Start chat** and pick who is chatting: a demo customer, or a new one with nothing on record.",
          "Type as the customer, or tap the choices the bot offers. The list button beside the message box asks for the main menu.",
          "Turn on **Trace** to see what each message was understood as and which version answered.",
        ),
        note(
          "The live workflows answer with the connections this server is set up with, so actions are real. To try changes that are not live yet, use a [test chat](tasks#try).",
        ),
      ],
      extra: { keywords: ["web chat", "full screen", "demo", "customer", "trace"] },
    }),
    entry({
      anchor: "save",
      title: "Save and share",
      blocks: [
        p(
          "**Save & share** keeps the chat under a name and gives it a view-only link. Without a name it is called after the customer’s last message. The link shows the words of the chat up to the last save, with phone numbers and email addresses hidden, and never how a reply was decided.",
        ),
        list(
          "**Save again** moves the link on to the latest message. The link itself stays the same.",
          "**Rename** changes the name on the list and on the link’s page.",
          "**Delete** ends the link for good. The conversation stays under [Conversations](conversations).",
        ),
        note(
          "A link opens only on this computer, because there is no sign-in. To show a chat to someone else, send them the downloaded text file.",
        ),
      ],
      extra: { keywords: ["link", "share", "saved", "rename", "delete", "download"] },
    }),
  ],
}

export const CONVERSATIONS_TOPIC: HelpTopic = {
  id: "conversations",
  group: "Try, test and go live",
  title: "Conversations",
  summary:
    "Every chat with the live workflows: find one, read it, and see how each reply was decided.",
  entries: [
    entry({
      anchor: "find",
      title: "Find a chat",
      blocks: [
        p(
          "The list shows the latest activity first. Search looks at what was typed and answered, and at the last four or more digits of a contact; contacts themselves are always masked. Test chats are not listed here.",
        ),
        table(
          ["Filter", "Meaning"],
          [
            [
              "Status",
              "**Open**: the chat can go on. **With a person**: someone from the team has it. **Closed**: it ended.",
            ],
            ["Language", "The language the bot answers in."],
            ["Workflow", "Chats in which this workflow started at least once."],
            [
              "Last activity",
              "When the chat last had a message: a quick range, or two days you pick.",
            ],
          ],
        ),
        note(
          "The filters are part of the page’s address, so you can bookmark them. A search that holds a phone number is left out of the address.",
        ),
      ],
      extra: { keywords: ["search", "filter", "history", "contact", "status", "language"] },
    }),
    entry({
      anchor: "read",
      title: "Read a chat",
      blocks: [
        p(
          "A chat opens with its transcript. Beside it are its details, the workflows it ran, each linked to the exact version that answered, and what the bot understood for every reply.",
        ),
        list(
          "**Download** saves the transcript as a text file.",
          "**Save & share** gives the chat a [view-only link](live-chat#save).",
          "A very long chat shows only its latest messages, and says so.",
        ),
      ],
      extra: { keywords: ["transcript", "download", "trace", "share"] },
    }),
  ],
}
