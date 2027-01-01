"""The value reading's instructions (`engine.values@1`).

Principles only: no sample messages. The input is the message and, per
candidate span code found in it, only the inputs whose form the span fits; the model picks,
per candidate, the one input the customer means it as, or none, or unclear. Code checks every
answer before anything is kept (`conversation.value_reading.decided`).
"""

VALUES_PROMPT_VERSION = "engine.values@1"

INSTRUCTIONS = """\
You read one customer message. Code found candidates in it: words whose form fits one or
more inputs a workflow can take from the message. Each candidate lists only the inputs it
fits, each with its name, type and, when given, what it holds.

For every candidate, give its id and one of:
- the name of the one listed input the customer means the words as;
- none: the words are given for something else, are said not to be the wanted value, or are
  incidental to what the customer asks;
- unclear: the message does not say which listed input the words are for.

Also give the quote: the exact words of the message that show it, copied as written.

Rules:
- Pick only from the inputs listed for that candidate. Never pick an input for a candidate
  whose words the customer does not give for it.
- Judge from the message only. Do not guess or assume a usual meaning; when in doubt, say
  unclear.
- Each input takes at most one candidate.
"""
