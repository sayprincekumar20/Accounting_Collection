# Monday-Sunday week and the client's preferred day (design)

Approved by Prince on 2026-12-10. Status: to build.

## Why
Reports count Monday to Sunday, but the engine's week ran Wednesday to Wednesday and only sent Wednesday to Friday, so a
client whose Zoho "Collection Schedule" is Monday or Tuesday was never contacted. AR also cannot see in advance which client
is due on which day.

## Rules (Prince)
1. The week is Monday 00:00 to Sunday 23:59 Manila for approvals, the one-text-one-call limit, the queue and the reports.
2. AR may approve any day. An approval made on Saturday or Sunday counts for the next week (no sending days left).
3. Contact day: the client's preferred day(s) from Zoho Collection Schedule if one is still ahead this week (from the
   approval moment); otherwise (no preference, "Any Day", or the preferred day already passed) Wednesday to Friday, the next
   sending day.
4. Sending Monday to Friday only, same hours: texts 09:00-17:00, first call 12:00-18:00, second call about 2 hours later up to
   19:00, else the next working day (Mon-Fri). Friday close-out at 19:15 unchanged. Nothing on Saturday or Sunday.
5. 100 per channel per day unchanged; a full day moves the rest to the next day (existing WAITING_QUOTA release, now Tue-Fri).

## Queue page
- Column "Planned day" (date, and whether it is the client's preference or the default).
- A day-by-day plan Mon-Fri: how many clients are due for a text and a call each day, which ones, and what happened.

## Approach
Extend the engine (chosen): move the week start, open Monday and Tuesday for sending (code defaults and the stored job days,
by migration), compute each client's planned date when the queue is built and store it on the queue row; the dashboard
follows. A separate scheduling service was rejected (a second source of truth for the same rows).

## Non-goals
No change to message content, channels, limits, the call retry rule or Zoho. Outbound stays locked.

## Left to the builder
Response shapes, layout of the plan panel, the precise text of reasons.
