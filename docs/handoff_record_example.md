# Hand-off record example: no reefer slot tonight (SHP1015, THR005)

When the service cannot find a safe slot, it does not invent one. It tells the driver plainly and gives a
coordinator one complete record. The record below was produced by the service itself, replaying seeded thread
THR005 at its own time (4 August 2026, 16:24). It is stored in the `escalations` table (`handoff_json`
column, plus `reason_code`, `sla_due_at` and `status`). Code: `escalate_to_coordinator` in
`setuhaul/conversation/tools.py`. Test: `test_ladder6_no_reefer_slot_escalates_with_complete_handoff`.

## What the driver sent and was told

- Driver: "Evening traffic. ETA 6:30. Can the reefer unload tonight?"
- Service: "I could not find a safe slot at SetuHaul Jaipur Distribution Centre for arrival 18:30. The main
  reason: the dock is closed then (maintenance). I've passed your case to a coordinator with all the details;
  they should contact you by 16:39. Nothing new has been booked. Your current booking (dock D5 at 17:00) is
  unchanged for now."

The driver hears: no slot, the main reason, that a person has it, by when, and that nothing changed.

## What the record contains

| Part | Field | In this case |
| --- | --- | --- |
| Driver | `driver` | DRV015, name and phone |
| Shipment | `shipment` | SHP1015 / ORD-260804-015, reefer, 15,000 kg, 60 min unload, HIGH priority, booked D5 at 17:00 |
| Facts gathered | `facts` | arrival 18:30 stated by the driver, cause: traffic, no finish deadline given |
| ETA and how sure | `eta`, `eta_confidence` | 18:30, HIGH (driver's own time; no GPS) |
| What was tried | `what_was_tried` | identify shipment, read backend facts, search slots (option set 1: none) |
| Why it failed | `why_it_failed` | D5 is the only reefer dock. Its slots after the 18:30 arrival (19:00, 20:00, 21:00) are all blocked by planned maintenance, 18:00–22:00; every earlier slot starts before the truck can arrive |
| Suggested next steps | `suggested_next_actions` | move or shorten the maintenance, check the cold chain can wait, decide on the 17:00 booking, re-send the failed email, call the driver |
| Response deadline | `sla`, `sla_due_at` | contact the driver within 15 minutes: by 16:39 |
| Other risks found | `shipment.communication_issues` | email OM004 to the night shift FAILED: it is not a confirmation |
| Who to call | `facility_contacts` | Jaipur coordinator, gate supervisor, shift manager |
| What changed | `booking_changes_made` | nothing; current bookings are untouched |

This historical record uses 15 minutes. Sandeep has since decided that reefer and critical cases need a 10-minute target, with an overdue re-alert and driver update; these are not yet implemented. See the [decision register](../deliverables/02_decision_register.md#10-what-happens-when-no-feasible-slot-exists). A retried message or a follow-up never opens a second record: one open hand-off per conversation is
enforced by a unique index.

## The full record

```json
{
  "booking_changes_made": "none by this hand-off; current bookings are unchanged",
  "created_at": "2026-08-04T16:24:00+05:30",
  "driver": {
    "driver_id": "DRV015",
    "driver_name": "Mohammed Salim",
    "phone": "+91-9000010015"
  },
  "driver_messages": [
    "Evening traffic. ETA 6:30. Can the reefer unload tonight?"
  ],
  "escalation_id": "ESC-156EE2144F10",
  "eta": "2026-08-04T18:30:00+05:30",
  "eta_confidence": "HIGH (DRIVER)",
  "facility_contacts": [
    {
      "contact_name": "Neha Bansal",
      "contact_role": "WAREHOUSE_COORDINATOR",
      "email": "neha.bansal@setuhaul.example",
      "phone": "+91-141-5001101"
    },
    {
      "contact_name": "Mahesh Verma",
      "contact_role": "GATE_SUPERVISOR",
      "email": "mahesh.verma@setuhaul.example",
      "phone": "+91-141-5001102"
    },
    {
      "contact_name": "Anita Joshi",
      "contact_role": "SHIFT_MANAGER",
      "email": "anita.joshi@setuhaul.example",
      "phone": "+91-141-5001103"
    }
  ],
  "facts": {
    "ask_only": false,
    "cause": "traffic",
    "delay_kind": null,
    "delay_minutes": null,
    "earliest_start": null,
    "eta": "2026-08-04T18:30:00+05:30",
    "eta_confidence": "HIGH",
    "eta_source": "DRIVER",
    "latest_finish": null,
    "latest_finish_answered": false,
    "needs_latest_finish": false
  },
  "reason": "No safe slot was found automatically.",
  "reason_code": "NO_FEASIBLE_SLOT",
  "shipment": {
    "appointment_problems": [],
    "checked_in_at": null,
    "communication_issues": [
      "OM004 EMAIL to night.shift@setuhaul.example 'Reefer slot exception for SHP1015' is FAILED (not a confirmation)"
    ],
    "current_appointment": {
      "appointment_id": "APT1015A",
      "dock": "D5",
      "end": "2026-08-04T18:00:00+05:30",
      "slot_id": "SLOT-JAI-066",
      "start": "2026-08-04T17:00:00+05:30",
      "status": "CONFIRMED"
    },
    "expected_unload_min": 60,
    "facility": "SetuHaul Jaipur Distribution Centre",
    "load_weight_kg": 15000,
    "open_pending_request": null,
    "order_reference": "ORD-260804-015",
    "priority": "HIGH",
    "required_dock_type": "REEFER",
    "shipment_id": "SHP1015",
    "status": "IN_TRANSIT",
    "temperature_control": true
  },
  "sla": "coordinator to contact the driver within 15 minutes",
  "sla_due_at": "2026-08-04T16:39:00+05:30",
  "status": "OPEN",
  "suggested_next_actions": [
    "Ask the warehouse whether the dock closure can be shortened or moved for this truck.",
    "Check whether the cold-chain load can wait safely (reefer unit running) until a reefer dock is free.",
    "Decide whether to keep or cancel the current booking (dock D5 at 17:00), which the driver will likely miss.",
    "Re-send the failed warehouse message by phone; it was never delivered.",
    "Call the driver and agree the plan."
  ],
  "what_was_tried": [
    {
      "at": "2026-08-04T16:24:00+05:30",
      "input": {
        "thread_id": "THR005"
      },
      "outcome": "IDENTIFIED SHP1015 thread link",
      "tool": "identify_driver_and_shipment"
    },
    {
      "at": "2026-08-04T16:24:00+05:30",
      "input": {
        "shipment_id": "SHP1015"
      },
      "outcome": {
        "checked_in_at": null,
        "current_appointment": "APT1015A",
        "status": "IN_TRANSIT"
      },
      "tool": "get_shipment_context"
    },
    {
      "at": "2026-08-04T16:24:00+05:30",
      "input": {
        "earliest_arrival": "2026-08-04T18:30:00+05:30",
        "latest_finish": null
      },
      "outcome": {
        "blocked_by": {
          "that slot is not open": 3,
          "the dock is closed then (maintenance)": 3
        },
        "option_version": 1,
        "options": [],
        "reasons": []
      },
      "tool": "get_feasible_options"
    }
  ],
  "why_it_failed": [
    "3 compatible slot(s): the dock is closed then (maintenance)",
    "3 compatible slot(s): that slot is not open"
  ]
}
```
