# Scenario 8: no safe automatic outcome, so a coordinator gets the full hand-off

Two cases have no safe automatic answer. First, DRV006's Gurugram shipment: the data has no operating-hour or dock rules for that site, so the service offers nothing automatically. Second, DRV015's reefer (THR005): the only refrigerated dock is in planned maintenance, and the email to the night shift (OM004) failed, so it is not a confirmation.

**[16:31] Manoj Sharma (DRV006):** ORD-260804-021 reaching 7 pm, which slots are available?
**Service:** I could not find a safe slot at SetuHaul Gurugram Cross-Dock for arrival 19:00. The main reason: the warehouse rules for this site are not on record. I've passed your case to a coordinator with all the details; they should contact you by 16:46. Nothing new has been booked.

**[16:32] Mohammed Salim (DRV015):** Evening traffic. ETA 6:30. Can the reefer unload tonight?
**Service:** I could not find a safe slot at SetuHaul Jaipur Distribution Centre for arrival 18:30. The main reason: the dock is closed then (maintenance). I've passed your case to a coordinator with all the details; they should contact you by 16:47. Nothing new has been booked. Your current booking (dock D5 at 17:00) is unchanged for now.

**[16:33] Mohammed Salim (DRV015):** Evening traffic. ETA 6:30. Can the reefer unload tonight?
**Service:** I could not find a safe slot at SetuHaul Jaipur Distribution Centre for arrival 18:30. The main reason: the dock is closed then (maintenance). I've passed your case to a coordinator with all the details; they should contact you by 16:47. Nothing new has been booked. Your current booking (dock D5 at 17:00) is unchanged for now.

**[16:34] Mohammed Salim (DRV015):** Any update?
**Service:** A coordinator has your case and should contact you by 16:47. Nothing has been booked or changed.

## What the coordinator sees (from the coordinator hand-off list in the API)


### Hand-off for SHP1015 (NO_FEASIBLE_SLOT, status OPEN, respond by 16:47)

| Part | Content |
|---|---|
| Driver | Mohammed Salim (DRV015), +91-9000010015 |
| Shipment | {"appointment_problems": [], "checked_in_at": null, "communication_issues": ["OM004 EMAIL to night.shift@setuhaul.example 'Reefer slot exception for SHP1015' is FAILED (not a confirmation)"], "current_appointment": {"appointment_id": "APT1015A", "dock": "D5", "end": "2026-08-04T18:00:00+05:30", "slot_id": "SLOT-JAI-066", "start": "2026-08-04T17:00:00+05:30", "status": "CONFIRMED"}, "expected_unload_min": 60, "facility": "SetuHaul Jaipur Distribution Centre", "load_weight_kg": 15000, "open_pending_request": null, "order_reference": "ORD-260804-015", "priority": "HIGH", "required_dock_type": "RE |
| Facts gathered | {"ask_only": false, "cause": "traffic", "claims_arrived": false, "delay_kind": null, "delay_minutes": null, "earliest_start": null, "eta": "2026-08-04T18:30:00+05:30", "eta_confidence": "HIGH", "eta_source": "DRIVER", "latest_finish": null, "latest_finish_answered": false, "needs_latest_finish": false} |
| ETA and confidence | 18:30 (HIGH (DRIVER)) |
| What was tried | identify_driver_and_shipment → IDENTIFIED SHP1015 thread link; get_shipment_context → {'checked_in_at': None, 'current_appointment': 'APT1015A', '; get_feasible_options → {'blocked_by': {'that slot is not open': 3, 'the dock is clo |
| Why it failed | 3 compatible slot(s): that slot is not open / 3 compatible slot(s): the dock is closed then (maintenance) |
| Suggested next actions | Ask the warehouse whether the dock closure can be shortened or moved for this truck. / Check whether the cold-chain load can wait safely (reefer unit running) until a reefer dock is free. / Decide whether to keep or cancel the current booking (dock D5 at 17:00), which the driver will likely miss. / Re-send the failed warehouse message by phone; it was never delivered. / Call the driver and agree the plan. |
| Response deadline | coordinator to contact the driver within 15 minutes |
| Booking changes made | none by this hand-off; current bookings are unchanged |
| Who to call | [{"contact_name": "Neha Bansal", "contact_role": "WAREHOUSE_COORDINATOR", "email": "neha.bansal@setuhaul.example", "phone": "+91-141-5001101"}, {"contact_name": "Mahesh Verma", "contact_role": "GATE_SUPERVISOR", "email": "mahesh.verma@setuhaul.example", "phone": "+91-141-5001102"}, {"contact_name": "Anita Joshi", "contact_role": "SHIFT_MANAGER", "email": "anita.joshi@setuhaul.example", "phone": "+91-141-5001103"}] |
| Completeness check | all 13 required parts present |

<details><summary>Full record (JSON)</summary>

```json
{
  "booking_changes_made": "none by this hand-off; current bookings are unchanged",
  "created_at": "2026-08-04T16:32:00+05:30",
  "driver": {
    "driver_id": "DRV015",
    "driver_name": "Mohammed Salim",
    "phone": "+91-9000010015"
  },
  "driver_messages": [
    "Evening traffic. ETA 6:30. Can the reefer unload tonight?"
  ],
  "escalation_id": "ESC-0DB83AFEBA1D",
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
    "claims_arrived": false,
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
  "sla_due_at": "2026-08-04T16:47:00+05:30",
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
      "at": "2026-08-04T16:32:00+05:30",
      "input": {
        "thread_id": "THR005"
      },
      "outcome": "IDENTIFIED SHP1015 thread link",
      "tool": "identify_driver_and_shipment"
    },
    {
      "at": "2026-08-04T16:32:00+05:30",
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
      "at": "2026-08-04T16:32:00+05:30",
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
    "3 compatible slot(s): that slot is not open",
    "3 compatible slot(s): the dock is closed then (maintenance)"
  ]
}
```

</details>

### Hand-off for SHP1021 (FACILITY_RULES_MISSING, status OPEN, respond by 16:46)

| Part | Content |
|---|---|
| Driver | Manoj Sharma (DRV006), +91-9000010006 |
| Shipment | {"appointment_problems": [], "checked_in_at": null, "communication_issues": [], "current_appointment": null, "expected_unload_min": 45, "facility": "SetuHaul Gurugram Cross-Dock", "load_weight_kg": 7200, "open_pending_request": null, "order_reference": "ORD-260804-021", "priority": "NORMAL", "required_dock_type": "STANDARD", "shipment_id": "SHP1021", "status": "ASSIGNED", "temperature_control": false} |
| Facts gathered | {"ask_only": true, "cause": null, "claims_arrived": false, "delay_kind": null, "delay_minutes": null, "earliest_start": null, "eta": "2026-08-04T19:00:00+05:30", "eta_confidence": "HIGH", "eta_source": "DRIVER", "latest_finish": null, "latest_finish_answered": false, "needs_latest_finish": false} |
| ETA and confidence | 19:00 (HIGH (DRIVER)) |
| What was tried | identify_driver_and_shipment → IDENTIFIED SHP1021 reference in message; get_shipment_context → {'checked_in_at': None, 'current_appointment': None, 'status; get_feasible_options → {'blocked_by': {'it starts before you can be there': 18, 'th |
| Why it failed | 18 compatible slot(s): the warehouse rules for this site are not on record / 18 compatible slot(s): it starts before you can be there |
| Suggested next actions | Confirm this facility's operating and dock rules; none are on record, so nothing can be offered automatically. / Decide whether an after-hours start can be approved, or offer the first slot on the next operating day. / Call the driver and agree the plan. |
| Response deadline | coordinator to contact the driver within 15 minutes |
| Booking changes made | none by this hand-off; current bookings are unchanged |
| Who to call | [{"contact_name": "Rohit Arora", "contact_role": "WAREHOUSE_COORDINATOR", "email": "rohit.arora@setuhaul.example", "phone": "+91-124-5001201"}, {"contact_name": "Vacant Position", "contact_role": "NIGHT_SHIFT_COORDINATOR", "email": null, "phone": "+91-124-5001209"}] |
| Completeness check | all 13 required parts present |

<details><summary>Full record (JSON)</summary>

```json
{
  "booking_changes_made": "none by this hand-off; current bookings are unchanged",
  "created_at": "2026-08-04T16:31:00+05:30",
  "driver": {
    "driver_id": "DRV006",
    "driver_name": "Manoj Sharma",
    "phone": "+91-9000010006"
  },
  "driver_messages": [
    "ORD-260804-021 reaching 7 pm, which slots are available?"
  ],
  "escalation_id": "ESC-158FA3DE2D13",
  "eta": "2026-08-04T19:00:00+05:30",
  "eta_confidence": "HIGH (DRIVER)",
  "facility_contacts": [
    {
      "contact_name": "Rohit Arora",
      "contact_role": "WAREHOUSE_COORDINATOR",
      "email": "rohit.arora@setuhaul.example",
      "phone": "+91-124-5001201"
    },
    {
      "contact_name": "Vacant Position",
      "contact_role": "NIGHT_SHIFT_COORDINATOR",
      "email": null,
      "phone": "+91-124-5001209"
    }
  ],
  "facts": {
    "ask_only": true,
    "cause": null,
    "claims_arrived": false,
    "delay_kind": null,
    "delay_minutes": null,
    "earliest_start": null,
    "eta": "2026-08-04T19:00:00+05:30",
    "eta_confidence": "HIGH",
    "eta_source": "DRIVER",
    "latest_finish": null,
    "latest_finish_answered": false,
    "needs_latest_finish": false
  },
  "reason": "No safe slot was found automatically.",
  "reason_code": "FACILITY_RULES_MISSING",
  "shipment": {
    "appointment_problems": [],
    "checked_in_at": null,
    "communication_issues": [],
    "current_appointment": null,
    "expected_unload_min": 45,
    "facility": "SetuHaul Gurugram Cross-Dock",
    "load_weight_kg": 7200,
    "open_pending_request": null,
    "order_reference": "ORD-260804-021",
    "priority": "NORMAL",
    "required_dock_type": "STANDARD",
    "shipment_id": "SHP1021",
    "status": "ASSIGNED",
    "temperature_control": false
  },
  "sla": "coordinator to contact the driver within 15 minutes",
  "sla_due_at": "2026-08-04T16:46:00+05:30",
  "status": "OPEN",
  "suggested_next_actions": [
    "Confirm this facility's operating and dock rules; none are on record, so nothing can be offered automatically.",
    "Decide whether an after-hours start can be approved, or offer the first slot on the next operating day.",
    "Call the driver and agree the plan."
  ],
  "what_was_tried": [
    {
      "at": "2026-08-04T16:31:00+05:30",
      "input": {
        "thread_id": "THR-GGN"
      },
      "outcome": "IDENTIFIED SHP1021 reference in message",
      "tool": "identify_driver_and_shipment"
    },
    {
      "at": "2026-08-04T16:31:00+05:30",
      "input": {
        "shipment_id": "SHP1021"
      },
      "outcome": {
        "checked_in_at": null,
        "current_appointment": null,
        "status": "ASSIGNED"
      },
      "tool": "get_shipment_context"
    },
    {
      "at": "2026-08-04T16:31:00+05:30",
      "input": {
        "earliest_arrival": "2026-08-04T19:00:00+05:30",
        "latest_finish": null
      },
      "outcome": {
        "blocked_by": {
          "it starts before you can be there": 18,
          "the warehouse rules for this site are not on record": 18
        },
        "option_version": 1,
        "options": [],
        "reasons": []
      },
      "tool": "get_feasible_options"
    }
  ],
  "why_it_failed": [
    "18 compatible slot(s): the warehouse rules for this site are not on record",
    "18 compatible slot(s): it starts before you can be there"
  ]
}
```

</details>

**What this shows:** the driver is told no slot exists, the main reason, that a person has the case and by when, and that nothing changed. The retry and the follow-up ("Any update?") opened no second record. The record carries the failed OM004 email so the coordinator knows the night shift was never told.
