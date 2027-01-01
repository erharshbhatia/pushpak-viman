"""The placement reading's instructions (`engine.placement@2`; `@3` adds the
menus the run already asked, for jumps, used only with `placement.jump`;
`@4` marks the option chosen at each and says a jump is a different option). `@5` (message
values) is retired: values in a message are read by the value reading
(`conversation.value_reading`). `@6` (base) and `@7` (jumps) replace @2 and
@4: the model quotes the request, and the request is never the value of a
question without options.

Principles only: no sample messages. The input lists the workflow's questions
(from `graph.analysis.question_map`) and the message; the model only says which questions
the message already answers and quotes the words that answer them. Code checks every
proposal before anything is kept (`conversation.placement.checked`).
"""

PLACEMENT_PROMPT_VERSION = "engine.placement@8"

INSTRUCTIONS = """\
You read one customer message against the questions a workflow may ask the customer later.
Report only questions the message already answers. Code checks every answer you give.

Rules:
- For each question the message answers, give the question's key, the value, and the quote:
  the exact words of the message that give the answer, copied as written.
- A question with options: the value is the id of the one option the message clearly picks.
- A question without options: the value is what the customer gave, as written in the message.
  When the question has a pattern, give the value only if the customer's words match it.
- The words a customer uses to say what they want can also answer a later question with
  options; report that question when they clearly do. Those words are never the value of a
  question without options: such a value must come from other words of the message that add
  a detail.
- Give request: the exact words of the message that say what the customer wants done,
  copied as written; leave it empty when the message only gives details.
- Some questions are shown in brief (a shortened prompt); read them by their options.
- Answer only from the message. Do not guess, assume a usual choice, or fill a question the
  message does not address. Leave a question out when the message is unclear about it.
- The question the customer was just asked, when shown, is not yours to answer.
- When the message answers nothing, return an empty list.
"""

JUMP_PROMPT_VERSION = "engine.placement@9"

JUMP_ADDITION = """\
- A question marked asked_before is a menu the customer already answered earlier in this
  workflow; the option they took there is marked chosen. When the message clearly asks for
  one of its other options instead of what is going on now, report that option: a jump is
  always a different option of a menu asked before, never the one already chosen, which is
  what is going on now. Consider every menu asked before, not only the nearest one; report
  the menu whose other option the message asks for. Never report one only because it is
  related to the message.
"""

JUMP_INSTRUCTIONS = INSTRUCTIONS + JUMP_ADDITION


PATHS_MARK = "+paths1"

PATHS_ADDITION = """\
- An option of a menu asked before may show then_asks: the question the workflow asks next
  once that option is taken. A message that asks for something which only that later
  question can give (a specific item or detail it asks for) asks for that option,
  even when the option's own label does not name it. Report the option, not the later
  question.
"""


GIVEN_MARK = "+given1"

GIVEN_ADDITION = """\
- given lists values the customer gave earlier in this chat, not in this message: where each
  was given, what it holds and its form, never the value itself. Reuse is separate from
  answers: the rules above about answering only from the message apply to answers, not to
  reuse.
- A question may show given_fits: the ids of given values whose type and form fit it. Under
  reuse, give one entry for every such pair (question key, given id). Set same to true when
  the question asks for the same thing the value was given for (the same identifier,
  reference or detail, however differently it is worded), false otherwise. The message need
  not mention the value: the customer is always asked before it is used. When the message
  points to the earlier value, quote those words.
- Set means_other only when the message itself says the customer now means a different one
  than the earlier value (another of the same kind); otherwise leave it false.
- An answer in the message itself always comes first: report it under answers.
- An empty message means the customer started by tapping a button: there are no answers,
  and reuse is judged by the questions alone.
"""


MEANING_MARK = "+meaning1"

MEANING_ADDITION = """\
- meaning, when given, is what the message says, restated in plain English by an earlier
  reading. Use it to understand the message, whatever language or script the message is in:
  when the meaning shows that the message picks an option, report that option, quoting the
  words of the message that say it, as written.
"""


def instructions_for(
    *, jumps: bool, paths: bool = False, given: bool = False, meaning: bool = False
) -> tuple[str, str]:
    """The instructions and their version: the base, plus each addition that applies
    (`+paths1`, options of menus asked before show the question they lead to;
    only with jumps, since only then are menus asked before shown; `+given1`,
    only when given values are sent, so a start without them sends the base unchanged;
    `+meaning1`, only when the reading's plain-English meaning is sent)."""
    if not jumps:
        text, version = INSTRUCTIONS, PLACEMENT_PROMPT_VERSION
    elif paths:
        text, version = JUMP_INSTRUCTIONS + PATHS_ADDITION, JUMP_PROMPT_VERSION + PATHS_MARK
    else:
        text, version = JUMP_INSTRUCTIONS, JUMP_PROMPT_VERSION
    if meaning:
        text, version = text + MEANING_ADDITION, version + MEANING_MARK
    if given:
        return text + GIVEN_ADDITION, version + GIVEN_MARK
    return text, version
