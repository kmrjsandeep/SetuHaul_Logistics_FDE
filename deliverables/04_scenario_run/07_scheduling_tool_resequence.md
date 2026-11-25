# Scenario 7: the scheduling tool proposes a new sequence after an ETA update or a gate check-in

The scheduling tool is advisory: it proposes an order of trucks and reserves nothing. This scenario uses the supplied 16:30 snapshot (the Jaipur evening window 17:00–21:00; SHP1002 still unloading on D2, so D2 is kept unavailable) with three trucks still to place: SHP1012 (no booking), SHP1013 and SHP1014 (pending requests). The tool is not yet connected to the chat agent, so the events below are fed to it as new facts.

**[16:30] Starting sequence:** SHP1014 on D1 at 17:00, SHP1013 on D4 at 17:00, SHP1012 on D4 at 18:00.
Waiting 150 min, priority violations 0, schedule changes 2, utilisation 37.5%.

**[16:34] Event:** Driver of SHP1012 reports a new ETA of 18:30.

**[16:34] After the ETA update:** SHP1014 on D1 at 17:00, SHP1013 on D4 at 17:00, SHP1012 on D1 at 19:00.
Waiting 82 min, priority violations 0, schedule changes 2, utilisation 37.5%.

**[17:05] Event:** SHP1012 checks in at the gate at 17:05.

**[17:05] After the gate check-in:** SHP1014 on D1 at 18:00, SHP1013 on D4 at 18:00, SHP1012 on D4 at 19:00.
Waiting 225 min, priority violations 0, schedule changes 2, utilisation 50.0%.

**What this shows:** after the ETA update, SHP1012 moves later (it cannot use a slot before it arrives) and the freed slot goes to the next truck; after the gate check-in the 17:00 starts have passed, so every proposal starts later. Priority decides order when slots are short (CRITICAL SHP1014 first), an early or waiting truck never wins by being early alone, and no proposal touched protected capacity or overlapped another (checked by this script). These are proposals: nothing was booked or promised to a driver.
