# Arrival time rule: two examples

The clock is 4 August 2026 at 16:30 in India. An explicit arrival time is the revised ETA. A stated total time until arrival is added to the current clock time, not to the original appointment. A repair duration alone is not an arrival time. If it is unclear whether a duration is repair time or total time until arrival, ask. A range or a low-confidence estimate requires a question, or the late end of a range can be used for feasibility if the driver is told. Nothing here promises a slot.

1. “I will reach by 18:45.” The revised ETA is 4 August at 18:45, high confidence. This is a reported arrival time.
2. “Repair will take 90 minutes.” The repair time is 90 minutes. There is no revised ETA: ask when the driver expects to arrive and whether the repair time is the total time until arrival. Adding 90 minutes to the clock would wrongly treat repair completion as arrival.

For comparison, “I will reach in 90 minutes total” gives 18:00, with medium confidence. The parser does not infer AM or PM from a bare 12-hour time unless the message provides a morning or evening context; it asks instead.

