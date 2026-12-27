# Architecture

When a delivery fails, the app chats with the customer, agrees on a fix, and saves it in Dellivery's transport system (the TMS). One idea shapes everything: **the AI only reads. Plain code decides, writes to the customer, and talks to the TMS.**

It is one Python program (FastAPI), the large box below, with one Postgres database. The program does two things at once: it answers web requests, and a background worker wakes up every 5 seconds.

```mermaid
flowchart TB
    page["Customer page"] --> chat
    test["Test endpoints"] --> chat
    desk["Desk console"] --> chat
    phone["Phone or browser call"] <-->|sound| bolna["Bolna<br/>speech to text, text to voice"]
    bolna <-->|words| chat

    subgraph app[" "]
        chat["Chat<br/>read, decide, save, answer"]
        chat --> read["Read<br/>word lists, then masking and AI"]
        chat --> decide["Decide<br/>fixed rules, no AI"]
        chat -->|after a yes| queue["Write queue<br/>one key for each change"]
        worker["Background worker<br/>every 5 seconds"] -->|sends what is left| queue
        worker --> intake["Intake<br/>finds new failed deliveries"]
        intake -->|opens a chat| chat
        queue --> client["TMS client<br/>28 calls a minute, retries"]
        intake --> client
    end

    read -->|masked text only| ai["Sarvam or Groq"]
    client --> tms["Dellivery TMS"]
    tms -.->|webhook: look now| intake
    app --- db[("Postgres")]
```

## The path of one message

Example: "Rohan ghar par nahi hai, parso shaam ko bhej do" (Rohan is not at home, send it the day after tomorrow in the evening).

1. **Save.** The message is stored first (`chat.py`). If this person has said STOP before, nothing more happens. Each chat handles one message at a time.
2. **Read without AI.** Word lists try first (`rules.py`). They answer only if they know every word. "Yes" or "kal shaam" ends here.
3. **Hide personal data.** "Rohan" is on no list of harmless words, so it is replaced (`masking.py`). The AI sees `[UNKNOWN1] ghar par nahi hai, parso shaam ko bhej do`.
4. **Ask the AI.** It fills in a fixed form: day word, time, address parts, wishes (`reader.py`). Code removes every day, time and address part that is not in the message. Only if a word such as "door" or "guard" is in it, a second small question looks for a note for the courier (`notes.py`). The note has only the customer's own words, and no hidden word, payment or insult.
5. **Decide.** Code turns "parso" into a date in India time (`dates.py`) and picks the next step (`decide.py`). Here it shows the date and asks "is this right?". Nothing goes to the TMS yet.
6. **The customer says yes.** The new state of the chat and the change for the TMS are saved together, in one transaction (`writes.py`).
7. **Send.** The change goes to the TMS with its key. We compare the answer with what we asked for.
8. **Answer.** Only now the customer reads "Done". All sentences are fixed texts in four languages (`texts.py`). A last check blocks words such as "refund" or "discount" (`replies.py`).

## The path of a call

A customer who does not answer can get one call. Here only visitors of our own page get it, because the numbers in the data may belong to strangers.

1. **Who is called.** `calls.py` checks the limits and that the visitor asked for the call: in the browser, or on a phone confirmed with a code. Then it gives Bolna the id of the chat and our first sentence.
2. **Each sentence.** Bolna turns speech into text and sends it to `voice.py` with a secret key. From there it takes the same path as a written message: read, decide, a yes, the write queue. Only the sentences are shorter, and always Hindi.
3. **The end.** After the goodbye our code tells Bolna to hang up. After 90 seconds the call ends in any case. If nothing was agreed, the desk gets the chat.

Bolna keeps the phone number, a recording and the text. We found no way to switch that off, so the page says it before the call.

## Data model

| Table | What one row in it is (`app/models.py`) |
|---|---|
| `ndrs` | One failed delivery from our own TMS account |
| `conversations` | One chat. Everything we remember about it is in one JSON field, `state` |
| `messages` | One message from customer, agent or desk, and what we understood |
| `tms_writes` | One change for the TMS: what, its key, its status, the number of tries |
| `events` | One line of history: a new status of a chat, or an answer of the TMS |
| `opt_outs` | One person who said STOP |
| `ai_requests` | One question to an AI: the masked text, the answer, the time, the tokens |
| `site_chats` | One chat that a visitor opened on the first page. We count these for the limits |
| `brands` | The settings of one brand |
| `guest_accounts` | The TMS key of a tester, encrypted |
| `phone_calls` | One call: its kind, its status, how it ended and what it cost |
| `call_numbers` | The phone number of a visitor, encrypted, and its code. Deleted after a day |

**What the database itself enforces**

- **`tms_writes.key` is unique.** One key can never become two saved changes.
- **The id from the TMS is the primary key of `ndrs`,** and a failed delivery is saved in one transaction with its chat. If we have it already, the database refuses both, so there is no second chat.
- **Account and person are the primary key of `opt_outs`.** Every TMS account has its own STOP list.

**What only our code enforces:** a message belongs to an existing chat (there are no foreign keys), a status is one of the known words, and `events` only grows. The timeline of a parcel is not a table. `timeline.py` puts it together when somebody opens the page.

## How a booking is never made twice

The TMS can book a delivery and then lose its answer. We cannot know if it worked, so we send it again.

1. **The key is saved before the first try.** It is made of the parcel, the action and the message in which the customer said yes. Every retry sends the same key, and the TMS ignores a key it has seen.
2. **A second yes finds nothing to save.** A chat handles one message at a time, and the first yes closes the question.
3. **Two chats that agree on the same day** would have two keys. So the queue looks at the last change of this parcel first, and adds nothing if it is the same. This is code, not a rule of the database: two chats in the same instant could both pass.
4. **The oldest goes first.** If Friday has no clear answer yet, Saturday waits. So a late Friday cannot win.
5. **"OK" is not enough.** The TMS also says OK when it ignores a key. So the answer must show our date and time.

The proof is in `tests/test_writes.py`: 100 bookings, 30% of the answers lost, exactly 100 bookings.

## When something is down

| What is down | What happens |
|---|---|
| **The TMS, for a short time** | The client tries again, with longer and longer waits. After about a minute (10 seconds on the customer page) the customer reads that the change is noted and we will confirm it here. The worker goes on, and the answer comes later |
| **The TMS, for longer** | The worker goes on with the same key until the TMS answers. After 30 minutes the desk gets the chat too. Only a booking ends without an answer, when its delivery time is over |
| **An AI service** | We ask the other one. If both are down, word lists read the message alone. They understand less, but nothing is saved without a yes, and an unclear yes sends no parcel back |
| **Bolna** | No call. The desk gets the chat, and everything else works |
| **Our program** | Changes and answers that wait are in the database. After a restart the worker goes on |
| **Our database** | The app cannot work. `/healthz` fails, so the host can see it |

A clear "no" from the TMS, for example for a Sunday, is not an outage and is never sent again. If the pincode was the problem, we ask for another one. Otherwise the desk takes over.

**There are two sandboxes,** one named in the pilot pack and one in the brief, and a key works in one of them only. The client asks the first one, and the second one if the first does not know the key or does not answer. Then it stays where the key worked (`tms.py`). This cannot book twice, because a sandbox that does not know the key changes nothing.

## Trade-offs

| We chose | Because | We gave up |
|---|---|---|
| The AI fills in a form and has no tools | We can explain a wrong booking, and the AI cannot promise a refund | Natural sentences |
| A yes before every change, except STOP | A wrong booking costs money | One more message in some chats |
| Two more tries, then the desk | One unclear message should not cost the desk a call | A second question may annoy some customers |
| Sarvam for Hindi, Hinglish and Tamil, Groq for English | We pay only for Indian languages. Each is the other's backup | Two services to explain. Groq's free plan ends at 100 calls a day |
| Bolna carries the calls, our code answers | The same rules as in the chat, so a call cannot book without a yes | One more service, and it keeps number and recording |
| One program with the worker inside | The TMS allows 30 calls a minute, and only one place counts them | No second copy: the counter and the locks of the chats are in memory |
| Postgres, and pages made on the server | Many can write at the same time. One language, no build step | One more service to run, and a plainer console |
| No locks in the write queue | After a crash we send again anyway, so a repeat must be harmless | Sometimes a call for nothing. We depend on the TMS remembering keys |
| Polling. The webhook only says "look now" | The webhook can lose events, and anybody could send one | At least two calls a minute, always |
| A chat only for failures of the last 24 hours | After a day the desk has most likely called already | Older ones wait until the desk starts a chat |
| A chat's state and brand settings are one JSON field | No new column for a new fact. The rules never change during a talk | The database cannot check it. New settings work only for new chats |

## Before real customers use it

- Move the call counter and the locks into the database, so that several copies can run.
- Let the database refuse the same change from two chats. Today only code checks it.
- Add a migration tool. Today the app creates missing tables, but never changes one.
- Give each person at the desk an own login.
