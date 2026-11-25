# Scenario 6: duplicate and retried messages produce no second booking

Driver DRV006's message is delivered twice (THR001 and THR009, the same WhatsApp message), and then the final "1" is sent three times, twice with the same idempotency key and once with a new key but the same message id.

**[10:05] Manoj Sharma (DRV006):** Traffic after Shahpura. Reaching around 11:20. Any slot after 12?
**Service:** I have your arrival as 11:20. Is the earliest start time 12 AM or PM?

**[10:05] Manoj Sharma (DRV006):** Traffic after Shahpura. Reaching around 11:20. Any slot after 12?
**Service:** I have your arrival as 11:20. Is the earliest start time 12 AM or PM?

**[10:06] Manoj Sharma (DRV006):** 11:20 am
**Service:** Possible slots at SetuHaul Jaipur Distribution Centre for arrival 11:20: 1) dock D3 at 15:00; 2) dock D4 at 15:00; 3) dock D3 at 16:00; 4) dock D4 at 16:00; 5) dock D3 at 17:00. Nothing is reserved or booked. If you want one, reply with its number.

**[10:06] Manoj Sharma (DRV006):** 12 pm
**Service:** Here are your options again. Possible slots at SetuHaul Jaipur Distribution Centre for arrival 11:20: 1) dock D3 at 15:00; 2) dock D4 at 15:00; 3) dock D3 at 16:00; 4) dock D4 at 16:00; 5) dock D3 at 17:00. Nothing is reserved or booked. If you want one, reply with its number.

**[10:07] Manoj Sharma (DRV006):** 1
**Service:** Booked and confirmed: dock D3 at 15:00 at SetuHaul Jaipur Distribution Centre. Your earlier 10:00 slot is released.

**[10:07] Manoj Sharma (DRV006):** 1
**Service:** Booked and confirmed: dock D3 at 15:00 at SetuHaul Jaipur Distribution Centre. Your earlier 10:00 slot is released.

**[10:07] Manoj Sharma (DRV006):** 1
**Service:** Booked and confirmed: dock D3 at 15:00 at SetuHaul Jaipur Distribution Centre. Your earlier 10:00 slot is released.

**What this shows:** database check after all five sends: shipment SHP1006 has **1** confirmed appointment and **0** hand-off records. The repeated delivery got the first reply word for word (marked as a duplicate), and the repeated "1" returned the first booking result each time. No second hold, booking or exception was created.
