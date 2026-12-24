# Discovery note: NDR rescue pilot

24 December 2026. Sources: the client brief, the kick-off call, 2,000 failed-delivery records, 300 sample chats, and 165 test calls to the TMS sandbox.

## The problem

About 18% of cash-on-delivery parcels fail on the first attempt. Dellivery's desk of 40 people phones customers from a spreadsheet and reaches about 35% of them, usually after the courier has marked the parcel for return. Each return (RTO) costs the brand ₹150 to ₹200. The real problem is speed and reach. Chat is only the way to get there.

In the records, 87% failed for a reason a short chat can fix: customer not reachable (38%), address problem (23%), wants a later date (14%), cash not ready (12%). The rest refused the parcel.

## Users

- **Customer:** wants the parcel on a day that suits them, in their own language.
- **NDR desk:** needs to see every chat and take over any of them.
- **Head of operations:** needs the number of rescued parcels and the cost of each.
- **Courier:** needs one correct booking. Double bookings are penalised.
- **Brand:** wants fewer returns, and no promises it did not approve.

## Today's process, and what changes

**Today:** the courier records why the delivery failed. The desk then phones from its spreadsheet, often too late.

**Pilot:** within minutes, the agent opens a chat with a question that fits the reason. It agrees one outcome, repeats it back, and saves it in the TMS only after a yes. If nobody answers, it sends one reminder and then hands over to the desk.

## How we measure success

| Metric | How it is calculated | Today | 4-week goal |
|---|---|---|---|
| RTO rate | Returned ÷ failed deliveries (see question 1) | 31% | Below 24% |
| Re-attempt success | Delivered ÷ re-attempts booked | Unknown | Above 70% |
| Time to resolve | Median, from failed delivery to outcome in the TMS | Unknown | Under 2 hours |
| First contact | Messaged within 30 minutes ÷ all we may message | Unknown | 100% |
| Cost per rescue | AI, message and hosting cost ÷ rescued parcels | Unknown | Under ₹10 |
| Must be zero | Double bookings, messages after STOP, promises of money | Unknown | 0 |

The sandbox showed me no delivery results, so the first two need real data. The console shows the rest. There, "rescued" means a re-attempt booked, an address corrected or a switch to prepaid, not a confirmed delivery.

## Scope

**In:** all five failure reasons. Four outcomes: new slot, corrected address with pincode check and landmark, switch to prepaid, confirmed return. English, Hindi, Hinglish and Tamil. One reminder, STOP, a polite close on abuse, and desk takeover. A timeline for every parcel, and a console with metrics. If time allows, a voice call when the reminder gets no answer.

**Out, and why:**
- **A real WhatsApp number:** I cannot count on business verification in 5 days. The pilot uses a WhatsApp-style web page.
- **Refunds, discounts and payments:** the first two are not allowed. The TMS sends payment links.
- **Contacting the numbers in the sample data:** they may belong to real people.
- **Predicting who will refuse:** the pack has no delivery history to learn from.

## What the TMS really does

| What I saw on 24 December | What the design does |
|---|---|
| A repeated key is ignored even if the new request is different, and the answer still says OK | Each key names the parcel, the action and the decision. We compare the answer with what we asked for |
| Without a key, the same request books twice | No write goes out without a key, saved before the first try |
| It accepts a booking after a confirmed return | That goes to the desk, as the parcel may be on its way back |
| STOP blocks later bookings and returns, and covers one parcel, not the person | Save the outcome first and STOP last. Keep our own STOP list by phone number |
| It accepts a Chennai pincode on a Mumbai address | We compare the pincode with the city and ask if they differ |
| The limit of 30 calls resets every clock minute. Reading the full list takes 40 calls, and new records land on the last page | Check the last pages often, the full list rarely, and let customer replies go first |
| 4 of 23 parcel reads failed. None of 91 writes did, so I never saw a lost answer | Retry with the same key. Our own test TMS loses answers on purpose |

## Risks

| Risk | What reduces it |
|---|---|
| Wrong day booked. "Kal" can mean yesterday or tomorrow | Code works out the date, and the customer confirms the weekday and date |
| The TMS is down or its answer is lost | Writes wait in a queue. The customer hears "booked" only after the TMS confirms |
| Personal data reaches an AI company | Phone numbers, names and addresses are hidden from the AI |
| A reply promises money | Commitments use fixed wording, never AI-written text |
| One language works worse than the others | Accuracy is reported per language, and unclear chats go to the desk |

## Questions for Dellivery

1. **Ritu:** is the 31% a share of all parcels, or only of failed deliveries? With about 18% failing at first, I assume failed deliveries.
2. **Ritu:** may we message at night? Half of the records failed between 9 PM and 9 AM. I assume yes, because the brief says 30 minutes.
3. **Legal:** does STOP cover one parcel or the person? I assume the person.
4. **Karan:** when a booked parcel is then returned, the TMS keeps the old delivery date. Does the courier's app follow the date or the return?
