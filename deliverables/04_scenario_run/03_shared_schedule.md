# Scenario 3: several requests against the same facility schedule

Four more drivers contact Jaipur within a few minutes, each with a different need (heavy load, urgent load, pending request, reefer). All of them are served from the same schedule, so each answer already reflects the bookings made before it.

**[09:36] Nitin Patil (DRV007):** Heavy trailer ETA 12:00. Original heavy-bay slot will be missed. What is next?
**Service:** Is the arrival time 12:00 AM or PM?

**[09:37] Nitin Patil (DRV007):** 12 pm
**Service:** Possible slots at SetuHaul Jaipur Distribution Centre for arrival 12:00: 1) dock D6 at 12:30 (needs warehouse approval); 2) dock D6 at 14:00 (needs warehouse approval); 3) dock D6 at 15:30 (needs warehouse approval); 4) dock D6 at 17:00 (needs warehouse approval); 5) dock D6 at 18:30 (needs warehouse approval). None is reserved yet. Reply with a number to book one.

**[09:38] Nitin Patil (DRV007):** 1
**Service:** Requested, not confirmed yet: dock D6 at 12:30 needs a warehouse check (special dock change). You will have an answer by 09:53.

**[09:40] Pradeep Jat (DRV014):** Origin released me late. ETA 11:25. This load is urgent. Can I get the first possible dock?
**Service:** Is the arrival time 11:25 AM or PM?

**[09:41] Pradeep Jat (DRV014):** 11:25 am
**Service:** Possible slots at SetuHaul Jaipur Distribution Centre for arrival 11:25: 1) dock D4 at 13:00 (needs warehouse approval); 2) dock D4 at 14:00 (needs warehouse approval); 3) dock D4 at 15:00 (needs warehouse approval); 4) dock D4 at 16:00 (needs warehouse approval); 5) dock D4 at 17:00 (needs warehouse approval). Nothing is reserved or booked. If you want one, reply with its number. Note: your request for dock D1 at 11:00 is still waiting for the warehouse (answer by 16:45).

**[09:42] Pradeep Jat (DRV014):** 1
**Service:** You already have a request for dock D1 at 11:00 waiting for the warehouse (answer by 16:45). It is not confirmed. I can't request another slot until it is answered or a coordinator cancels it.

**[09:44] Kailash Gurjar (DRV013):** I am late by one hour.
**Service:** What time do you expect to reach SetuHaul Jaipur Distribution Centre? Please include AM or PM.

**[09:45] Kailash Gurjar (DRV013):** reaching 11:00 am
**Service:** Possible slots at SetuHaul Jaipur Distribution Centre for arrival 11:00: 1) dock D1 at 13:00; 2) dock D3 at 13:00; 3) dock D1 at 14:00; 4) dock D1 at 15:00; 5) dock D4 at 13:00 (a higher-priority load is also considering it). None is reserved yet. Reply with a number to book one. Note: your request for dock D2 at 11:00 is still waiting for the warehouse (answer by 16:45).

**[09:47] Deepak Saini (DRV010):** Reaching 10:55 am, which slots are possible?
**Service:** Possible slots at SetuHaul Jaipur Distribution Centre for arrival 10:55: 1) dock D5 at 12:00; 2) dock D5 at 13:00; 3) dock D5 at 14:00; 4) dock D5 at 15:00; 5) dock D5 at 16:00. Nothing is reserved or booked. If you want one, reply with its number.

**[09:48] Deepak Saini (DRV010):** 1
**Service:** Booked and confirmed: dock D5 at 12:00 at SetuHaul Jaipur Distribution Centre. Your earlier 11:00 slot is released.

**Coordinator view (from the API) of what this run has added to the Jaipur schedule so far:**

| Appointment | Shipment | Status | Dock | Start | Answer due |
|---|---|---|---|---|---|
| APT-2D05ACB1504F | SHP1010 | CONFIRMED | D5 | 12:00 | — |
| APT-172DD4B1F0C0 | SHP1016 | PENDING_CONFIRMATION | D6 | 12:30 | 09:53 |
| APT-E3615740FFB7 | SHP1012 | CONFIRMED | D3 | 14:00 | — |

**What this shows:** the heavy load only ever saw the heavy dock (D6), and its booking went to the warehouse because heavy-dock changes need a human. The reefer saw only the reefer dock (D5) and was booked at once. The urgent driver DRV014 already had a request waiting for the warehouse, so the service told them plainly and booked nothing new (one open request per truck). The driver DRV013 was shown options and reminded of their waiting request. No slot appears twice in the table above.
