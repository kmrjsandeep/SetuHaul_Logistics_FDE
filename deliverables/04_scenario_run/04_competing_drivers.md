# Scenario 4: two drivers compete for the same capacity

DRV001 (LOW priority) and DRV009 (CRITICAL priority) are shown the same 13:00 slot on dock D1. Showing options reserves nothing, so both can see it. Policy: priority decides the order options are offered, but nobody is bumped, and whoever confirms first wins. DRV001 happens to confirm first.

**[09:51] Rajesh Kumar (DRV001):** What slots are possible after 1 PM if I reach around 12:45?
**Service:** Is the arrival time 12:45 AM or PM?

**[09:51] Rajesh Kumar (DRV001):** 12:45 pm
**Service:** Possible slots at SetuHaul Jaipur Distribution Centre for arrival 12:45, starting from 13:00: 1) dock D1 at 13:00; 2) dock D3 at 13:00; 3) dock D4 at 13:00; 4) dock D1 at 14:00; 5) dock D4 at 14:00. Nothing is reserved or booked. If you want one, reply with its number.

**[09:52] Vikram Solanki (DRV009):** Late. ORD-260804-009 reaching 12:30 pm, which slots are possible?
**Service:** Possible slots at SetuHaul Jaipur Distribution Centre for arrival 12:30: 1) dock D1 at 13:00 (needs warehouse approval); 2) dock D4 at 13:00 (needs warehouse approval); 3) dock D1 at 14:00 (needs warehouse approval); 4) dock D4 at 14:00 (needs warehouse approval); 5) dock D1 at 15:00 (needs warehouse approval). Nothing is reserved or booked. If you want one, reply with its number.

**[09:53] Rajesh Kumar (DRV001):** 1
**Service:** Booked and confirmed: dock D1 at 13:00 at SetuHaul Jaipur Distribution Centre. Your earlier 12:00 slot is released.

**[09:53] Vikram Solanki (DRV009):** 1
**Service:** Sorry, dock D1 at 13:00 is no longer available (another truck is booked there). Nothing was booked for you. Fresh options: Possible slots at SetuHaul Jaipur Distribution Centre for arrival 12:30: 1) dock D4 at 13:00 (needs warehouse approval); 2) dock D1 at 14:00 (needs warehouse approval); 3) dock D4 at 14:00 (needs warehouse approval); 4) dock D1 at 15:00 (needs warehouse approval); 5) dock D3 at 15:00 (needs warehouse approval). Nothing is reserved or booked. If you want one, reply with its number.

**[09:54] Vikram Solanki (DRV009):** 1
**Service:** Requested, not confirmed yet: dock D4 at 13:00 needs a warehouse check (critical load). You will have an answer by 10:09. Your current booking at 11:00 stays until then.

**What this shows:** one winner, one told plainly ("no longer available ... Nothing was booked for you") and re-offered fresh options without the taken slot. The CRITICAL driver's re-booked slot needs warehouse approval because CRITICAL loads always do. Priority did not let a later confirmation take a slot that was already confirmed.
