# Memory design

Two kinds of memory, both scoped to the authenticated user and both visible to them.

## Conversation memory (short term)

* Every message is stored in `messages`, linked to its conversation by a composite foreign key on
  `(conversation_id, user_id)`, so a message can never be attached to another user's conversation.
* Each run receives the last 10 messages of its conversation (each cut to 500 characters) and the most
  recent completed brief, so "make it more playful" works without repeating the request.
* Every 12 messages a summary is written (`summarise_conversation`, prompt `summary.v1`) and passed to later
  runs instead of the full history, which keeps prompts small in long conversations.
* Users can delete a conversation (its messages, runs, events and approvals cascade) from History.

## Preference memory (long term)

Stored in `user_memories` as `(category, key, value)` with `category` one of `visual_style`, `colours`,
`content_format`, `typography`, `tone`, `other`.

**Explicit only.** A preference is saved in exactly two ways, recorded in `source`:

| Source | How |
|---|---|
| `explicit` | The user asks in chat ("remember I prefer minimal layouts") and the `save_preference` path saves what the extractor found, or the user adds it on the Memory page |
| `confirmed_suggestion` | After a draft is created the Copilot may *suggest* a preference (for example the style that was used); it is saved only if the user presses Save |

The model never writes memory on its own initiative; a database check constraint rejects any other source.

**Use.** When personalisation is on, the Brief Agent receives the preferences and must list each one it used
in `personalised_from_memory`; the UI shows those, so the user can see why a brief looks the way it does.
Preferences fill gaps; they never override what the user asked for in the current message.

**Controls (Memory page and API).** View all, add, edit, delete one, delete all (`DELETE /memories`), and a
personalisation switch that stops preferences being read at all without deleting them.

**Retention.** Each preference expires `memory_retention_days` after it was last saved (default 180, set
per user). Expired rows are purged whenever memory is read. At most 50 preferences per user.

**Safety.** Values are length-limited (300 characters), pass through the same input guard as messages, and
are given to the model as data inside the prompt's data section, never as instructions. A test proves that a
preference saved by one user is never visible to another.

## What is not remembered

Photos and media contents (only metadata from the adapter is used, per request), approval decisions as
preferences, and anything inferred about the user that they did not state. Guest accounts and everything they
own are deleted after 24 hours.
