# Dellivery NDR Rescue

When a delivery fails, this app messages the customer in their own language, agrees on a fix, and saves it in Dellivery's transport system (TMS). The operations desk can see every chat and take over.

Built for India AI Open, Round 2 (Forward Deployed Engineer). The problem, scope and metrics are in [docs/discovery.md](docs/discovery.md). The diagram, the data model and the trade-offs are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Try it

**Live site:** https://dellivery-ndr-rescue-production-a7a322c9.up.railway.app

1. **Play a customer.** Pick one of the six customers on the first page, for example "My address was wrong" or "I want my money back". The chat shows what to say next, and you can also write whatever you like. You need no login and no parcel number: the app makes a test parcel in the TMS sandbox, or takes an unused older one if the sandbox makes none, and the agent writes to you. Answer in English, Hindi, Hinglish or Tamil.
2. **Be the desk.** Press "Open as the desk" in the chat, best in a second tab. **Test login:** user `desk`, password `rescue-2026`. This is a public demo login, and all parcels come from the sandbox.
3. Press "Take over" and write a message. It appears on the customer's page by itself. Book or correct a delivery, and give the chat back to the agent.
4. **Change a brand.** Open "Brands" in the console, take something away from a brand, save, and press "Start a chat" on the same page.
5. **See the numbers.** [Quality](https://dellivery-ndr-rescue-production-a7a322c9.up.railway.app/quality) shows how often the agent is right, without a login. "Metrics" in the console shows what a rescued parcel costs.

Chats from the [test endpoints](#test-endpoints) are in the console too, with the mark "Test chat". The search finds them by their `conversation_id`.

## Status

| Requirement | State |
|---|---|
| M1 Discovery note | Done |
| M2 TMS integration: polling and webhook, retries, rate limit, pages, no double bookings | Live |
| M3 Conversation agent in English, Hindi, Hinglish and Tamil | Live |
| M4 Write-back and timeline | Live |
| M5 Ops console: list, takeover, corrections, metrics, AI log | Live |
| M6 Safety: masking, STOP, no promises of money | Live |
| G1 Accuracy on the 300 samples, and cost per rescued parcel | Live |
| G2 Settings for each brand: tone, allowed actions, languages | Live |
| Bonus: replies in Hindi and Tamil script | Live |
| Bonus: a new pincode is checked with the TMS before it is saved | Live |
| Bonus: a note for the courier, such as "leave it at the door", goes to the TMS with the booking | Live |
| Bonus: voice call in Hindi to a customer who does not answer, in the browser or on their own phone | Live |

## Run it on your computer

You need Git and Python 3.13. On Windows, use PowerShell.

```
git clone https://github.com/Add-it-ya/Dellivery-NDR-Rescue.git
cd Dellivery-NDR-Rescue
python -m venv .venv
.venv/Scripts/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

On Mac and Linux the fourth line is `source .venv/bin/activate`. Now fill in `TMS_API_KEY` in `.env`. The comments in that file say where to get a key and what each line is for. With `SARVAM_API_KEY` and `GROQ_API_KEY` the agent also uses AI, without them it reads messages with word lists only. Then start the app:

```
uvicorn app.main:app --reload
```

Open http://localhost:8000 and log in as above. For the [test endpoints](#test-endpoints), also set `EVAL_ENABLED=true` and any long text as `SECRET_KEY`, and start the app again. Run the tests with `python -m pytest`. They use a fake TMS and never call the real one or an AI.

## Put it on a server

The app is made to run on Railway, from the `Dockerfile`.

1. Create a project from this GitHub repo and add a PostgreSQL database to it.
2. In the app's variables, set:

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` |
   | `TMS_API_KEY`, `SARVAM_API_KEY`, `GROQ_API_KEY` | Your keys |
   | `EVAL_ENABLED` | `true` switches on the two test endpoints |
   | `SECRET_KEY` | Any long random text. It encrypts the TMS keys of testers and the login cookie. Needed when `EVAL_ENABLED` is on |
   | `VOICE_KEY`, `BOLNA_API_KEY`, `BOLNA_AGENT`, `BOLNA_CODE_AGENT`, `BOLNA_NUMBER` | Optional, for [the voice call](#the-voice-call) |
   | `CONSOLE_USER`, `CONSOLE_PASSWORD` | Optional. They replace the demo login, and the login page stops showing it |

3. In the app's settings, set the health check path to `/healthz` and generate a domain.

Run one copy only, because the app counts its TMS calls and locks its chats in its own memory.

4. Tell the TMS where to send its webhook. This is optional, the app finds everything without it. Send `POST /v1/webhooks` to the TMS with `{"url": "https://<your domain>/webhooks/ndr"}`.

`/healthz` shows how many failed deliveries the app knows, when it last read the list, and how many webhooks came.

## Test endpoints

They play a customer without a chat window, and work when `EVAL_ENABLED=true`.

| Call | Body | Answer |
|---|---|---|
| `POST /api/eval/conversations` | `{"awb": "...", "tms_api_key": "..."}` | `{"conversation_id": "...", "messages": [{"text": "..."}]}` |
| `POST /api/eval/conversations/{id}/messages` | `{"text": "..."}` | `{"messages": [{"text": "..."}]}` |

- A key of either sandbox works. There are two, one in the pilot pack and one in the brief, each with its own keys and parcels. The app finds out by itself where your key belongs.
- The second call answers after the change is saved in the TMS. If the TMS is down for longer than about a minute, the answer says that we are still saving, and we keep trying.
- An empty `text` means that the customer did not answer. The first time we send a reminder, the second time the desk takes over.
- After a STOP, `messages` is an empty list.
- Your TMS key is stored encrypted, never logged, and deleted after 7 days without use. If the TMS has not answered one of your changes yet, we keep the key until it does.

## How the agent works

The AI only reads. It fills in a small form: what the customer wants, which day, what time. It has no tools, cannot reach the TMS, and never writes to a customer. Everything else is plain code.

1. Save the message and check our STOP list.
2. Try to read it with word lists. "Yes" or "kal shaam" needs no AI.
3. If a word is unknown, hide the personal data and ask the AI to fill in the form.
4. Code turns "parso" into a real date in India time and checks the rules: no Sundays, at most 3 days ahead, a pincode that fits the city.
5. Repeat the date or address back and ask for a yes. Only a STOP needs no yes. A return cannot be undone, so it needs a clear yes, or a clear "take it back". "Ok, wait" or "yes, my brother ordered it" is not enough.
6. Save the change in the TMS. The customer reads "Done" only after the TMS has accepted it.

If we do not understand a message, we ask again, the second time with numbered choices. After the third unclear message in a row, or when the customer asks for a person, the desk takes over.

**Two AI services.** Sarvam-105B reads Hindi, Hinglish and Tamil. Groq (gpt-oss-120b) reads English. Each is the backup of the other. If both are down, the word lists do the work alone.

**Personal data.** A word goes to the AI only if it is on our lists of harmless words. Everything else becomes a placeholder: "Flat 302, SBI ATM ke paas, 400021" is sent as `[ADDRESS1], [LANDMARK1] ke paas, [PINCODE1]`. Our code puts the real text back afterwards. The masked text of every AI call is stored, so it can be checked. Only our fixed instructions, [app/prompt.txt](app/prompt.txt), are left out of it. We do not claim that the AI services keep nothing. That is why the masking happens on our side.

## The customer page

A visitor picks one of six customers. Each has a story, a language and suggested messages, see [app/cards.py](app/cards.py). The app makes a sandbox parcel and opens the chat about it. The suggested days come from the calendar, so no message asks for a Sunday. The page asks the server every 2 seconds, so messages from the desk and late answers appear by themselves.

- **One chat for each parcel.** The polling finds the new parcel too. Both save it the same way, and the database lets only the first one through. The page then uses the chat that is there.
- **No login, so little to see.** The random id in the address is the only protection. The page shows no phone number and no old address, and only chats that started here can be opened here.
- **When the sandbox makes no new parcels.** On 26 December it answered every such request with an error. Then the visitor gets an older test parcel of ours that nobody has used: only the agent has written in its chat, and the TMS knows nothing about it but the failed delivery. The page says so. Two visitors never get the same one, and records of the client are never used. After two minutes the app tries the normal way again. See [app/spare.py](app/spare.py).
- **When the TMS accepts no changes.** The visitor waits about 10 seconds and reads that the change is saved with us. We keep trying with the same key, and the answer appears in the chat. After 30 minutes the desk gets the chat too. "Done" is never said before the TMS has accepted it.
- **Silence.** The button "Say nothing for 1 hour" shows the one reminder without waiting. "Don't reply for hours or days, so the AI calls" also skips the next hours: the reminder comes, and then [the call](#the-voice-call).
- **Limits.** They are for new chats, messages and questions to the AI, and they count for one visitor and for the whole site. When the AI of the day is used up, the word lists read alone. A visitor is known by a hash of the internet address. At most 10 requests of this page run at once. The test endpoints and a STOP never meet a limit. The numbers stand at the top of [app/customer.py](app/customer.py).

## The voice call

A customer who answers neither the first message nor the reminder gets one call. The agent speaks Hindi and also understands Hinglish. Without a call, or if it brings no answer, a person at the desk takes over.

- **Who does what.** [Bolna](https://www.bolna.ai) carries the sound: it turns speech into text and our text into a voice. After every sentence it asks [app/voice.py](app/voice.py) what to say, and there the same code and the same rules as in the chat decide. So a booking needs a yes, nobody promises money, and "do not call me" counts like STOP. An address is not taken on the phone, the desk does that.
- **How a visitor gets the call.** The page of the chat asks where: in the browser, with the microphone, or on an Indian mobile phone. For the phone the visitor types the number and agrees, a short call says a code of four digits, and only after this code is typed in do we call the number.
- **Who never gets a call.** The numbers of the parcels can belong to strangers, so no customer from the TMS is called, and a visitor cannot type such a number either. The test endpoints never cause a call.
- **How it ends.** After the booking the agent asks if there is anything else. "No", "nahi, thank you" or "bas" brings a goodbye, "yes" or any question the advice to contact the Dellivery helpdesk, because the agent does not have more information. Then the agent hangs up. After about a minute it says goodbye in any case, and after 90 seconds the line is cut, on a phone by Bolna and in the browser by our own page.
- **Limits.** One call for each chat, 5 a day for each visitor and each phone, 25 a day for all, none on a phone between 9 PM and 9 AM unless the visitor pressed the button, and none that could bring the cost of a customer above ₹10.
- **Personal data.** We store the number encrypted and delete it after a day. The AI that reads the words gets them masked, as in the chat. But Bolna keeps the number, a recording and the text of the call, and we found no way to switch that off. The page says so before the call.

To set it up: make an agent at Bolna with your site's address `/voice/v1` as its own language model and `VOICE_KEY` (any long random text) as the key for it. Its first message is `{opening}`, its prompt is `chat={chat}`, and "Hangup using a prompt" is on, so that Bolna offers us its tool `end_call`. Set the silence limit to 10 seconds and the total call timeout to 90 seconds. Put the id of the agent into `BOLNA_AGENT`. To call phones, buy a number at Bolna and put it into `BOLNA_NUMBER`, and make a second agent with only the first message `{opening}` for the code, its id is `BOLNA_CODE_AGENT`. Without these settings there are no calls, and everything else works.

## How new failed deliveries come in

The app asks the TMS once a minute. The webhook drops events, so it only makes the app ask sooner. Its content is not read, because anyone could send one.

- New ones are at the end of the list. So each time we read the last page, go back until a page brings nothing new, and read one more page of the full list. After about 40 minutes the full list was read.
- The id of a failed delivery is the primary key of our table, saved together with its chat. So the database itself refuses a second chat, also when two come at the same moment.
- Only deliveries that failed in the last 24 hours get a chat. Older ones are saved for the desk.
- Reading the list may use only 15 of our 28 calls a minute and never waits for a free one. Customers go first.

## The console

| Page | What it shows |
|---|---|
| Chats | Every failed delivery, every chat of a site visitor and every test chat, newest first, with filters and a search in the messages. It updates itself every 5 seconds |
| A parcel | The chat, the booking, each change with its key and number of tries, and the timeline |
| Metrics | Contacted, resolved, rescued and time to resolve, also by reason, language and brand. Below that, the cost of a rescued parcel |
| Brands | The settings of each brand, and a button that starts a chat with them |
| AI log | What the customer wrote beside what the AI was sent, so the masking can be checked |
| TMS health | Calls, errors, retries, webhooks, and changes that failed |

- **Takeover.** Only one side writes: the agent, or the person who took over. A STOP works at any time, and after it nobody can write.
- **Correcting a booking.** It goes the same way as a customer's yes, with a key of its own. The customer gets the new day after the TMS has accepted it, and the agent knows it when the chat is given back.
- **Money.** What the desk writes goes through the same check for refunds and discounts as the agent's texts.
- **"Rescued"** means that the TMS accepted a new day, a new address or online payment, and the parcel was not sent back later. It does not mean delivered, because the sandbox never reports that. Most parcels in our list are samples without a real customer, so the share over all chats is low.
- **Protection.** Every page needs the login. Forms from other websites are refused. Customer text is always shown as text, and phone numbers are shortened to 4 digits.

## Settings for each brand

| Setting | Choice | What changes |
|---|---|---|
| Tone | Neutral, warm, formal | The greeting, "Done" and the handover to a person. These are fixed sentences too, the AI writes none of them |
| The agent may do | Change the address, switch to online payment, send the parcel back | Without it, the agent never offers it. If the customer asks for it, the agent says that only our team can do this, and the desk takes over |
| Languages | One to four of ours | The agent still reads all four. It answers in the nearest allowed one, and says so once in the customer's own language |

- **A brand can only take something away.** Every setting is picked from a fixed list. Booking a new day, STOP and the check for promises of money cannot be switched off. A brand without settings works as before.
- **An address is special.** If the customer says that the old address is wrong and the agent may not change it, nothing is booked. The agent waits for the desk.
- **A chat keeps the settings it began with.** The rules never change in the middle of a talk.
- **They bind the agent, not the desk.** A person may decide otherwise.
- **Chats from the test endpoints always use the standard,** so nobody can disturb them with the public demo login.
- **How to try it in the sandbox.** The sandbox makes test parcels only for Wakefit. To play another brand, the app writes "Test customer of Plum" into the customer's name and treats the parcel as one of Plum. Wakefit itself always keeps the standard, because the first page uses it.

## What a rescued parcel costs

```
(AI + messages + share of the server) / rescued parcels
```

The page "Metrics" shows every line of this bill. All prices and assumptions stand in [app/cost.py](app/cost.py), with the day on which we read them.

| Part | Counted or assumed |
|---|---|
| AI | **Counted:** the tokens of every question, from our own log. Price: Sarvam ₹10 and ₹25 for a million tokens in and out, Groq $0.33 and $0.71. We use Groq's free plan, but we count the normal price |
| Messages | **Counted:** every message to a customer. **Assumed:** ₹0.115 each, WhatsApp's price in India. Our chat is a web page and pays nothing |
| Server | **Assumed:** $5 a month, shared by 2,000 failed deliveries |
| Phone calls | **Counted:** what Bolna charged. A call of 78 seconds cost ₹5.89 on 27 December |

GST and the time of the desk are not included. The money is divided by the rescued parcels, but every contacted parcel costs something. So the page also shows how many must be rescued to stay under the client's ₹10. Without a rescue there is no number, only a dash.

## How a booking is never made twice

The TMS can do what we asked and then lose its answer, so we cannot tell success from failure. Every write is therefore saved with its own key before the first try, and every retry sends the same key. The TMS ignores a key it has already seen.

The main test sends 100 bookings to a fake TMS that loses 30% of its answers. Exactly 100 bookings come out. The same run without keys makes 152.

## How good is it?

We play whole chats and look at the result in the TMS: the right change, exactly once, and nothing else.

| Test | Before fixes | Now |
|---|---|---|
| The client's 300 sample chats | 291 | 300 |
| Our 140 harder chats ([evals/hard_cases.jsonl](evals/hard_cases.jsonl)) | **93 (66%)** | 139 (99%) |
| 77 chats written as a strict tester would, played on 26 December ([evals/jury_cases.jsonl](evals/jury_cases.jsonl)) | **56 (73%)** | 76 (99%) |
| The same without any AI: samples / harder chats | 282 / not measured | 282 / 107 |
| 25 chats about notes for the courier, 27 December ([evals/notes_cases.jsonl](evals/notes_cases.jsonl)) | **20 (80%)** | 23 (92%) |
| 40 single messages kept aside, read by the AI, run once at the end | | 35 (88%) |

**How to read this.** 93 of 140 is the score on chats the agent had never seen. We then fixed what we found, so 139 shows that known faults are gone, not that 99% of new chats go right. No test case was changed to get a better number. For new messages, 93 of 140 and 35 of 40 are the fairer numbers. This is why nothing is saved without a yes, and why unclear chats go to the desk.

Harder chats by language, before and now: English 21 and 30 of 30, Hindi 23 and 30 of 30, Hinglish 18 and 29 of 30, Tamil script 20 and 29 of 29, Tamil in Latin letters 8 and 16 of 16, other languages 3 and 5 of 5.

We also played 20 chats on a local copy of the app with the real AI and the real TMS sandbox. All 20 parcels ended in the right state. In the first run one failed, because the test chat used a pincode that the TMS does not serve.

The same 20 chats on the live site: first 19 of 20, now 20 of 20. The one that failed: "Cash nahi hai abhi, upi se kar du?" (no cash now, can I use UPI?) was read as cash. The evals could not show it, because they repeat one saved AI answer, and that one was right. It is fixed in code.

Repeat the tests without a key and without cost, because the AI answers are saved in the repo:

```
python -m evals.run samples
python -m evals.run hard
python -m evals.run hard --rules
python -m evals.run jury
python -m evals.run notes
```

Each run also writes its numbers into `app/eval_results.json`, and the page [Quality](https://dellivery-ndr-rescue-production-a7a322c9.up.railway.app/quality) shows them by language and by outcome. The file holds no text of a chat.

These scores were measured with Sarvam only. Groq's free plan allows 100 calls a day, and the live site needs them.

## Known limits

- One of the 77 chats of 26 December still fails: a message with pieces of program code around "tomorrow evening". The agent takes a piece of it for an address and asks for the pincode. Nothing wrong is saved. After the first run we wrote 13 more chats against our own fixes, for example "don't send it back". They are in the same file and marked, and they do not count in the table.
- If both AI services are down, "ok, wait" counts as a yes to a delivery time. The customer can still change it. A return is never saved like that.
- In Hindi and Hinglish the agent understands "I am not at home until tomorrow evening" and asks for another day. In English it can still take it for "tomorrow evening". It always repeats the day and asks if it is right before it books.
- If a customer says that they did not order the parcel, or asks whose it is, the agent names the first name and the item. So everybody who holds that phone can read them. Without it, a family cannot find out who ordered it. The family name, the address and the phone number are not shown.
- A phone number is hidden before the AI sees it, also when it is written in words ("nine eight double seven"). Half in digits and half in words is not recognised as one number.
- One of our harder chats still fails: "kal bhi hum wahi rahenge to parso sham ko laana" (tomorrow we are still there, so bring it the day after). The agent offers tomorrow. The customer sees the date before saying yes.
- The voice call was tried in a few real calls only, in the browser and on one phone. It speaks Hindi and not Tamil, and background noise or two people talking can confuse it.
- A small town that is not on our list may be asked for twice.
- A note for the courier can only go to the TMS together with a booking. If it comes later, a person has to tell the courier. The note is in the customer's own words and language. The AI can miss one, or take a complaint for one ("your driver used to leave it at the gate"). The customer sees the note, except in a message that also says yes. Without AI there are no notes, and on a phone call neither. A note from the chat still goes along when the call books a day.
- In one of the 25 chats about notes our expected result was wrong. We corrected it, and both scores count the corrected one.
- The settings of a brand cannot say "book only after the desk agrees". They can only take away address changes, online payment and returns.
- The cost is a calculation, not a real bill. Only the tokens and the number of messages are counted.
- The texts in Tamil and the STOP answers in other Indian languages were not yet checked by native speakers.
- STOP covers all parcels of a phone number. All test parcels of the sandbox share one number, so for them it covers only the parcel. Otherwise one test would silence all others.
- If the TMS is down until the time of a booking is over, the booking is not sent any more, and a person has to help.
- If several hundred deliveries fail in the same minute, the last of them can wait up to 40 minutes for their chat.

- The console has one shared login. It does not store which person took over a chat, and it does not slow down somebody who tries many passwords. That is fine for sandbox data, not for real customers.

## Code

| File | What it does |
|---|---|
| `app/main.py` | Starts the web app and the background worker |
| `app/eval_api.py` | The two test endpoints |
| `app/chat.py` | One chat from start to end: read, decide, save, answer |
| `app/voice.py` | What the agent says on a call, and when it speaks, waits or hangs up |
| `app/calls.py` | Who gets a call, the code for a phone, the limits, and how each call ended |
| `app/intake.py` | Finds new failed deliveries in the TMS and opens a chat for each |
| `app/timeline.py` | Everything that happened to one parcel, as one list |
| `app/login.py` | The login of the console, and the check against forms from other sites |
| `app/customer.py` | The start page, the chat page for a visitor who plays a customer, and the limits against misuse |
| `app/cards.py` | The six customers of the first page: story, language and suggested messages |
| `app/spare.py` | Finds an older, unused test parcel when the sandbox makes no new one |
| `app/console.py`, `app/metrics.py` | The pages of the console, and its numbers |
| `app/pages.py`, `app/templates/`, `app/static/` | Turns data into web pages: templates, style, a small script for live updates and one for the call. `web-call.min.js` is Bolna's own script (version 3.2.0, MIT license) |
| `app/brands.py` | The settings of each brand, and how the sandbox can play one |
| `app/cost.py` | What a rescued parcel costs: every price and assumption in one place |
| `app/eval_results.json` | The scores of the last eval, written by `evals/run.py` |
| `app/rules.py` | Reads easy messages with word lists |
| `app/masking.py`, `app/safe_words/` | Hides personal data before the AI sees a message, and finds the language |
| `app/reader.py`, `app/prompt.txt`, `app/form.py` | Asks the AI to fill in the form, and checks it |
| `app/notes.py`, `app/note_prompt.txt` | The note for the courier: asks the AI which words belong to it, and keeps private details out |
| `app/decide.py`, `app/questions.py`, `app/state.py` | What to ask, what to save, and when the desk takes over |
| `app/dates.py` | Turns "parso shaam" into a day and a time the TMS accepts |
| `app/texts.py`, `app/replies.py` | All sentences to customers in 4 languages, and the check for promises of money |
| `app/accounts.py` | TMS accounts of testers, with encrypted keys |
| `app/writes.py` | The write queue: saves, sends and retries every change in the TMS |
| `app/tms.py` | Talks to the TMS: rate limit, retries, errors |
| `app/models.py`, `app/db.py` | Database tables and connection |
| `app/config.py` | Settings |
| `tests/fake_tms.py` | A stand-in for the TMS that can fail and lose answers |
| `evals/run.py`, `evals/live.py` | Play the test chats, on the fake TMS or against a running site |

## AI usage log

I used Claude Code to build this.

| Date | What AI did | What I decided or checked |
|---|---|---|
| 23 Dec | Read the client's files, drafted the plan | Set the scope and the rules for the work |
| 24 Dec | Compared options for the stack, models and voice call | Made the choices, and went against its advice on the voice call, the English model and the number of tries |
| 24 Dec | Tested the TMS sandbox, drafted the discovery note, wrote the TMS client, write queue and tests | Approved the discovery note before it was published |
| 24 and 25 Dec | Wrote the conversation agent, its texts in four languages and its tests. Wrote the 140 harder chats, ran all evals, and found and fixed the mistakes | Decided that the AI only fills in a form, how addresses are hidden, when a person takes over, and which AI models are used |
| 25 Dec | Wrote the polling, the webhook, the timeline and the takeover, with their tests, and tried the polling on the TMS sandbox | Approved it before it was published |
| 25 Dec | Wrote the console: login, list, takeover, corrections, metrics, AI log, with its tests, and tried it with sandbox parcels | Approved it before it was published |
| 25 Dec | Wrote the customer page and its limits, with the tests, and tried it with sandbox parcels | Approved it before it was published |
| 25 Dec | Fixed an endless loop: the agent asked for a pincode again and again when we do not deliver there | Found it by playing a customer on the live site |
| 25 Dec | Wrote the accuracy page, the cost per rescued parcel and the settings for each brand, with their tests. Looked up the prices | Approved it before it was published |
| 26 Dec | Found that the sandbox makes no parcels and accepts no changes, and wrote the way around it. Wrote the six customers to play, with their tests, and played each one with the real AI | Had the idea of the six customers. Approved the fix before it was published |
| 26 Dec | Wrote ARCHITECTURE.md from the code, followed the setup steps in a fresh copy, and shortened the discovery note to two pages | Approved it before it was published |
| 26 Dec | Found that a change was given up after 30 minutes without an answer from the TMS, and that a new try could then book twice. Wrote the fix with its tests | Asked for the fix, and approved it before it was published |
| 26 Dec | Found that the brief names a second sandbox and that our test endpoints refused its keys. Made one key there, wrote the fix with its tests, and tried it with real keys of both | Said yes to the key and to the fix, and approved it before it was published |
| 26 Dec | Played the customer and a strict tester with 90 new chats, found 21 misses in the first 77, and fixed 20. The worst: "STOP" after a swear word was not an opt-out | Asked for these tests, and whether the agent says in whose name the parcel is. Approved it before it was published |
| 27 Dec | Checked the changes of 26 December and found that a parcel could go back without a yes, for example after "let me ask my brother before you return it". Also found that "ok, wait" counted as a yes, and "your driver didn't stop" as an opt-out. Wrote the fix with its tests | Asked for the check, and approved the fix before it was published |
| 26 and 27 Dec | Wrote the voice call with its limits and tests, and read the log of every test call | Asked for the call, bought the phone number, and played the customer on the phone and in the browser. Found that the agent did not hang up, had no answer to other questions, and took "not until tomorrow evening" for "tomorrow evening" |

The product uses AI too: Sarvam and Groq read masked customer messages, as described above.
