# Scenario 2: the driver asks for later options and compares them

Same driver and thread as scenario 1. The driver asks for later slots, asks which is best, then chooses.

**[09:33] Arjun Das (DRV012):** Anything later, after 2 pm?
**Service:** Possible slots at SetuHaul Jaipur Distribution Centre for arrival 11:10, starting from 14:00, finishing by 15:00: 1) dock D1 at 14:00; 2) dock D3 at 14:00; 3) dock D4 at 14:00. None is reserved yet. Reply with a number to book one.

**[09:34] Arjun Das (DRV012):** Which is faster?
**Service:** Here are your options again. Nothing is booked yet: to choose one, reply with its number. Possible slots at SetuHaul Jaipur Distribution Centre for arrival 11:10, starting from 14:00, finishing by 15:00: 1) dock D1 at 14:00; 2) dock D3 at 14:00; 3) dock D4 at 14:00. None is reserved yet. Reply with a number to book one.

**Comparison of the later options (computed by this script from the option data, because the service only re-lists options and does not compare them itself, see Known gaps):**

| # | Dock | Starts | Unload ends | Minutes after the 11:10 arrival | Needs warehouse approval |
|---|---|---|---|---:|---|
| 1 | D1 | 14:00 | 14:45 | 170 | no |
| 2 | D3 | 14:00 | 14:45 | 170 | no |
| 3 | D4 | 14:00 | 14:45 | 170 | no |

**[09:35] Arjun Das (DRV012):** Is D3 at 14:00 better than D1 at 14:00?
**Service:** Dock D3 at 14:00 is option 2 and is still possible. Nothing is booked. To book it, reply 2. Possible slots at SetuHaul Jaipur Distribution Centre for arrival 11:10, starting from 14:00, finishing by 15:00: 1) dock D1 at 14:00; 2) dock D3 at 14:00; 3) dock D4 at 14:00. None is reserved yet. Reply with a number to book one.

**What this shows (question about named slots):** the driver named two slots in a question. The service answered and booked nothing (checked in the database: no hold, no appointment). Only an explicit choice books.

**[09:35] Arjun Das (DRV012):** 2
**Service:** Booked and confirmed: dock D3 at 14:00 at SetuHaul Jaipur Distribution Centre.

**What this shows:** a narrower search (after 2 pm) gave a second, versioned set of options. The driver picked D3 at 14:00; the slot was held, all checks ran again, and it was booked in one step. The earlier option set is now out of date and cannot be booked.
