# Audit query results

Source: supplied SQLite snapshot, opened with URI `mode=ro` and `query_only=ON`. NULL is shown as `NULL`. Each query is executed as one statement.

## F00

Query: [queries/F00.sql](queries/F00.sql)

```sql
WITH events AS (
  SELECT 'shipments.actual_departure_ts' AS source, actual_departure_ts AS ts FROM shipments WHERE actual_departure_ts IS NOT NULL
  UNION ALL SELECT 'shipments.created_at' AS source, created_at AS ts FROM shipments WHERE created_at IS NOT NULL
  UNION ALL SELECT 'shipments.updated_at' AS source, updated_at AS ts FROM shipments WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'appointments.booked_at' AS source, booked_at AS ts FROM appointments WHERE booked_at IS NOT NULL
  UNION ALL SELECT 'appointments.confirmed_at' AS source, confirmed_at AS ts FROM appointments WHERE confirmed_at IS NOT NULL
  UNION ALL SELECT 'appointments.cancelled_at' AS source, cancelled_at AS ts FROM appointments WHERE cancelled_at IS NOT NULL
  UNION ALL SELECT 'appointments.updated_at' AS source, updated_at AS ts FROM appointments WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'appointment_slots.created_at' AS source, created_at AS ts FROM appointment_slots WHERE created_at IS NOT NULL
  UNION ALL SELECT 'dock_status_events.created_at' AS source, created_at AS ts FROM dock_status_events WHERE created_at IS NOT NULL
  UNION ALL SELECT 'facility_checkins.gate_in_ts' AS source, gate_in_ts AS ts FROM facility_checkins WHERE gate_in_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.yard_queue_enter_ts' AS source, yard_queue_enter_ts AS ts FROM facility_checkins WHERE yard_queue_enter_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.dock_in_ts' AS source, dock_in_ts AS ts FROM facility_checkins WHERE dock_in_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.unload_start_ts' AS source, unload_start_ts AS ts FROM facility_checkins WHERE unload_start_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.unload_end_ts' AS source, unload_end_ts AS ts FROM facility_checkins WHERE unload_end_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.gate_out_ts' AS source, gate_out_ts AS ts FROM facility_checkins WHERE gate_out_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.updated_at' AS source, updated_at AS ts FROM facility_checkins WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'chat_threads.opened_at' AS source, opened_at AS ts FROM chat_threads WHERE opened_at IS NOT NULL
  UNION ALL SELECT 'chat_threads.closed_at' AS source, closed_at AS ts FROM chat_threads WHERE closed_at IS NOT NULL
  UNION ALL SELECT 'chat_messages.message_ts' AS source, message_ts AS ts FROM chat_messages WHERE message_ts IS NOT NULL
  UNION ALL SELECT 'driver_exceptions.reported_at' AS source, reported_at AS ts FROM driver_exceptions WHERE reported_at IS NOT NULL
  UNION ALL SELECT 'eta_updates.created_at' AS source, created_at AS ts FROM eta_updates WHERE created_at IS NOT NULL
  UNION ALL SELECT 'operational_messages.sent_at' AS source, sent_at AS ts FROM operational_messages WHERE sent_at IS NOT NULL
) SELECT source,ts FROM events ORDER BY julianday(ts) DESC,source LIMIT 10;
```

10 row(s):

```text
source | ts
appointments.updated_at | 2026-08-04T16:30:00+05:30
shipments.updated_at | 2026-08-04T16:30:00+05:30
eta_updates.created_at | 2026-08-04T16:25:00+05:30
operational_messages.sent_at | 2026-08-04T16:25:00+05:30
chat_messages.message_ts | 2026-08-04T16:24:08+05:30
chat_messages.message_ts | 2026-08-04T16:24:00+05:30
chat_threads.opened_at | 2026-08-04T16:24:00+05:30
driver_exceptions.reported_at | 2026-08-04T16:24:00+05:30
appointments.updated_at | 2026-08-04T12:35:00+05:30
shipments.updated_at | 2026-08-04T12:35:00+05:30
```

## F01

Query: [queries/F01.sql](queries/F01.sql)

```sql
SELECT (SELECT count(*) FROM facilities) facilities, (SELECT count(*) FROM docks) docks, (SELECT count(*) FROM shipments) shipments, (SELECT count(*) FROM appointment_slots) slots;
```

1 row(s):

```text
facilities | docks | shipments | slots
2 | 9 | 21 | 106
```

## F02

Query: [queries/F02.sql](queries/F02.sql)

```sql
SELECT rule_id, facility_id, rule_type, rule_value, description FROM facility_rules WHERE active_flag=1 ORDER BY rule_id;
```

6 row(s):

```text
rule_id | facility_id | rule_type | rule_value | description
RULE001 | FAC-JAI-01 | CHECKIN_EARLY_LIMIT_MIN | 60 | Trucks may check in up to 60 minutes before the booked slot.
RULE002 | FAC-JAI-01 | NO_SHOW_GRACE_MIN | 30 | A truck may be marked no-show 30 minutes after the slot starts if it has not checked in.
RULE003 | FAC-JAI-01 | REEFER_DOCK_REQUIRED | TRUE | Temperature-controlled loads must use dock D5.
RULE004 | FAC-JAI-01 | HEAVY_DOCK_REQUIRED_KG | 25000 | Loads above 25,000 kg must use the heavy dock.
RULE005 | FAC-JAI-01 | LAST_NEW_START_TIME | 21:00 | No new unloading operation should start after 21:00 without manual approval.
RULE006 | FAC-GGN-01 | NO_SHOW_GRACE_MIN | 20 | A truck may be marked no-show 20 minutes after the slot starts.
```

## F03

Query: [queries/F03.sql](queries/F03.sql)

```sql
SELECT shipment_id, latest_eta_ts, expected_unload_min FROM shipments WHERE shipment_id IN ('SHP1006','SHP1011');
```

2 row(s):

```text
shipment_id | latest_eta_ts | expected_unload_min
SHP1006 | 2026-08-04T11:20:00+05:30 | 45
SHP1011 | 2026-08-04T10:45:00+05:30 | 90
```

## F04

Query: [queries/F04.sql](queries/F04.sql)

```sql
SELECT t.thread_id,t.shipment_id,t.driver_id,t.thread_intent,m.chat_message_id,m.message_text FROM chat_threads t JOIN chat_messages m USING(thread_id) WHERE t.thread_id IN ('THR001','THR003','THR005','THR007','THR008','THR009','THR010','THR011','THR012') ORDER BY t.thread_id,m.message_ts;
```

15 row(s):

```text
thread_id | shipment_id | driver_id | thread_intent | chat_message_id | message_text
THR001 | SHP1006 | DRV006 | REPORT_DELAY | MSG001 | Traffic after Shahpura. Reaching around 11:20. Any slot after 12?
THR001 | SHP1006 | DRV006 | REPORT_DELAY | MSG002 | Your current slot is 10:00–11:00 at Jaipur DC. I can check compatible slots after your declared ETA. Do you have a latest time by which unloading must finish?
THR003 | SHP1013 | DRV013 | REPORT_DELAY | MSG005 | I am late by one hour.
THR003 | SHP1013 | DRV013 | REPORT_DELAY | MSG006 | Does one hour mean your new arrival time is 11:00 AM, or that the delay may continue for another hour?
THR005 | SHP1015 | DRV015 | REPORT_DELAY | MSG009 | Evening traffic. ETA 6:30. Can the reefer unload tonight?
THR005 | SHP1015 | DRV015 | REPORT_DELAY | MSG010 | The reefer dock is planned for maintenance from 6 PM. I cannot find a valid same-day reefer slot from the current schedule, so this needs operations review.
THR007 | SHP1003 | DRV003 | EARLY_ARRIVAL | MSG012 | I am already at the gate. Can I get a dock now instead of waiting for 9?
THR007 | SHP1003 | DRV003 | EARLY_ARRIVAL | MSG013 | I can check current dock availability, but arriving early does not automatically give priority over trucks already scheduled or waiting.
THR008 | SHP1004 | DRV004 | CHECK_STATUS | MSG014 | I reached late and am in the yard. Has a new dock been assigned?
THR009 | SHP1006 | DRV006 | REPORT_DELAY | MSG015 | Traffic after Shahpura. Reaching around 11:20. Any slot after 12?
THR010 | NULL | DRV004 | UNKNOWN | MSG016 | I will be late by 45 minutes.
THR010 | NULL | DRV004 | UNKNOWN | MSG017 | You have two shipments assigned today. Are you referring to ORD-260804-004 or the later ORD-260804-020?
THR011 | SHP1017 | DRV001 | ASK_SLOT_OPTIONS | MSG018 | What slots are possible after 1 PM if I reach around 12:45?
THR012 | SHP1019 | DRV008 | CHECK_STATUS | MSG019 | Is my 4 PM slot still active?
THR012 | SHP1019 | DRV008 | CHECK_STATUS | MSG020 | The shipment and its appointment were cancelled. Please contact dispatch before travelling.
```

## F05

Query: [queries/F05.sql](queries/F05.sql)

```sql
SELECT s.shipment_id,s.driver_id,s.vehicle_id,s.current_status,s.priority_code,s.required_dock_type,s.load_weight_kg,s.expected_unload_min,v.effective_eta_ts,a.appointment_id,a.appointment_status,sl.slot_id,sl.slot_start_ts,sl.slot_end_ts FROM shipments s JOIN v_latest_eta v USING(shipment_id) LEFT JOIN appointments a ON a.shipment_id=s.shipment_id AND a.is_current=1 LEFT JOIN appointment_slots sl USING(slot_id) WHERE s.shipment_id IN ('SHP1002','SHP1003','SHP1004','SHP1005','SHP1006','SHP1008','SHP1009','SHP1010','SHP1012','SHP1013','SHP1014','SHP1015','SHP1016','SHP1017','SHP1019') ORDER BY s.shipment_id;
```

15 row(s):

```text
shipment_id | driver_id | vehicle_id | current_status | priority_code | required_dock_type | load_weight_kg | expected_unload_min | effective_eta_ts | appointment_id | appointment_status | slot_id | slot_start_ts | slot_end_ts
SHP1002 | DRV002 | VEH002 | IN_DOCK | HIGH | STANDARD | 19000 | 70 | 2026-08-04T07:58:00+05:30 | APT1002 | IN_PROGRESS | SLOT-JAI-015 | 2026-08-04T08:00:00+05:30 | 2026-08-04T09:00:00+05:30
SHP1003 | DRV003 | VEH003 | WAITING | LOW | STANDARD | 7000 | 45 | 2026-08-04T08:20:00+05:30 | APT1003 | CONFIRMED | SLOT-JAI-002 | 2026-08-04T09:00:00+05:30 | 2026-08-04T10:00:00+05:30
SHP1004 | DRV004 | VEH004 | WAITING | NORMAL | STANDARD | 13500 | 60 | 2026-08-04T09:20:00+05:30 | APT1004 | CONFIRMED | SLOT-JAI-016 | 2026-08-04T09:00:00+05:30 | 2026-08-04T10:00:00+05:30
SHP1005 | DRV005 | VEH006 | WAITING | HIGH | STANDARD | 20500 | 75 | 2026-08-04T09:05:00+05:30 | APT1005 | CONFIRMED | SLOT-JAI-030 | 2026-08-04T09:00:00+05:30 | 2026-08-04T10:00:00+05:30
SHP1006 | DRV006 | VEH015 | IN_TRANSIT | HIGH | STANDARD | 7800 | 45 | 2026-08-04T11:20:00+05:30 | APT1006 | CONFIRMED | SLOT-JAI-045 | 2026-08-04T10:00:00+05:30 | 2026-08-04T11:00:00+05:30
SHP1008 | DRV008 | VEH012 | CANCELLED | LOW | STANDARD | 6500 | 50 | 2026-08-04T09:45:00+05:30 | NULL | NULL | NULL | NULL | NULL
SHP1009 | DRV009 | VEH009 | IN_TRANSIT | CRITICAL | STANDARD | 20000 | 75 | 2026-08-04T10:50:00+05:30 | APT1009 | CONFIRMED | SLOT-JAI-046 | 2026-08-04T11:00:00+05:30 | 2026-08-04T12:00:00+05:30
SHP1010 | DRV010 | VEH010 | IN_TRANSIT | HIGH | REEFER | 16000 | 55 | 2026-08-04T10:55:00+05:30 | APT1010 | CONFIRMED | SLOT-JAI-060 | 2026-08-04T11:00:00+05:30 | 2026-08-04T12:00:00+05:30
SHP1012 | DRV012 | VEH012 | IN_TRANSIT | NORMAL | STANDARD | 8000 | 45 | 2026-08-04T11:10:00+05:30 | NULL | NULL | NULL | NULL | NULL
SHP1013 | DRV013 | VEH013 | IN_TRANSIT | NORMAL | STANDARD | 14000 | 60 | 2026-08-04T11:00:00+05:30 | APT1013A | PENDING_CONFIRMATION | SLOT-JAI-018 | 2026-08-04T11:00:00+05:30 | 2026-08-04T12:00:00+05:30
SHP1014 | DRV014 | VEH014 | IN_TRANSIT | CRITICAL | STANDARD | 21000 | 75 | 2026-08-04T11:25:00+05:30 | APT1014A | PENDING_CONFIRMATION | SLOT-JAI-004 | 2026-08-04T11:00:00+05:30 | 2026-08-04T12:00:00+05:30
SHP1015 | DRV015 | VEH005 | IN_TRANSIT | HIGH | REEFER | 15000 | 60 | 2026-08-04T18:30:00+05:30 | APT1015A | CONFIRMED | SLOT-JAI-066 | 2026-08-04T17:00:00+05:30 | 2026-08-04T18:00:00+05:30
SHP1016 | DRV007 | VEH007 | IN_TRANSIT | HIGH | HEAVY | 31000 | 90 | 2026-08-04T12:00:00+05:30 | NULL | NULL | NULL | NULL | NULL
SHP1017 | DRV001 | VEH001 | IN_TRANSIT | LOW | STANDARD | 11500 | 50 | 2026-08-04T12:45:00+05:30 | APT1017 | CONFIRMED | SLOT-JAI-005 | 2026-08-04T12:00:00+05:30 | 2026-08-04T13:00:00+05:30
SHP1019 | DRV008 | VEH008 | CANCELLED | NORMAL | STANDARD | 11000 | 60 | 2026-08-04T16:00:00+05:30 | NULL | NULL | NULL | NULL | NULL
```

## F06

Query: [queries/F06.sql](queries/F06.sql)

```sql
SELECT dock_event_id,dock_id,event_type,event_start_ts,event_end_ts,reason FROM dock_status_events ORDER BY dock_event_id;
```

3 row(s):

```text
dock_event_id | dock_id | event_type | event_start_ts | event_end_ts | reason
DEVT001 | DOCK-JAI-D3 | BREAKDOWN | 2026-08-04T09:15:00+05:30 | 2026-08-04T13:00:00+05:30 | Hydraulic dock leveller failure
DEVT002 | DOCK-JAI-D5 | MAINTENANCE | 2026-08-04T18:00:00+05:30 | 2026-08-04T22:00:00+05:30 | Planned refrigeration power maintenance
DEVT003 | DOCK-JAI-D2 | CAPACITY_REDUCTION | 2026-08-04T08:00:00+05:30 | 2026-08-04T09:20:00+05:30 | Unload overrun from prior shift reduced turnover speed
```

## F07

Query: [queries/F07.sql](queries/F07.sql)

```sql
SELECT eta_update_id,shipment_id,declared_eta_ts,confidence_code,created_at FROM eta_updates WHERE shipment_id IN ('SHP1006','SHP1013','SHP1015','SHP1017') ORDER BY shipment_id,created_at;
```

5 row(s):

```text
eta_update_id | shipment_id | declared_eta_ts | confidence_code | created_at
ETA005 | SHP1006 | 2026-08-04T10:50:00+05:30 | MEDIUM | 2026-08-04T08:50:00+05:30
ETA006 | SHP1006 | 2026-08-04T11:20:00+05:30 | HIGH | 2026-08-04T09:35:00+05:30
ETA008 | SHP1013 | 2026-08-04T11:00:00+05:30 | LOW | 2026-08-04T09:20:00+05:30
ETA010 | SHP1015 | 2026-08-04T18:30:00+05:30 | HIGH | 2026-08-04T16:25:00+05:30
ETA012 | SHP1017 | 2026-08-04T12:45:00+05:30 | LOW | 2026-08-04T09:55:00+05:30
```

## F08

Query: [queries/F08.sql](queries/F08.sql)

```sql
SELECT a.appointment_id,a.shipment_id,a.appointment_status,a.is_current,a.replaced_appointment_id,sl.slot_id,v.availability_status FROM appointments a JOIN appointment_slots sl USING(slot_id) JOIN v_slot_availability v USING(slot_id) WHERE a.appointment_id IN ('APT1008','APT1012A','APT1016A','APT1018','APT1019') ORDER BY a.appointment_id;
```

5 row(s):

```text
appointment_id | shipment_id | appointment_status | is_current | replaced_appointment_id | slot_id | availability_status
APT1008 | SHP1008 | CANCELLED | 0 | NULL | SLOT-JAI-017 | AVAILABLE
APT1012A | SHP1012 | CANCELLED | 0 | NULL | SLOT-JAI-003 | OCCUPIED
APT1016A | SHP1016 | CANCELLED | 0 | NULL | SLOT-JAI-072 | AVAILABLE
APT1018 | SHP1018 | NO_SHOW | 0 | NULL | SLOT-JAI-019 | AVAILABLE
APT1019 | SHP1019 | CANCELLED | 0 | NULL | SLOT-JAI-051 | AVAILABLE
```

## F09

Query: [queries/F09.sql](queries/F09.sql)

```sql
SELECT sl.slot_id,sl.slot_start_ts,sl.slot_end_ts,sl.slot_status,v.availability_status FROM appointment_slots sl JOIN docks d USING(dock_id) JOIN v_slot_availability v USING(slot_id) WHERE d.dock_id='DOCK-JAI-D5' AND julianday(sl.slot_end_ts)>julianday('2026-08-04T18:30:00+05:30') ORDER BY sl.slot_start_ts;
```

4 row(s):

```text
slot_id | slot_start_ts | slot_end_ts | slot_status | availability_status
SLOT-JAI-067 | 2026-08-04T18:00:00+05:30 | 2026-08-04T19:00:00+05:30 | BLOCKED | BLOCKED
SLOT-JAI-068 | 2026-08-04T19:00:00+05:30 | 2026-08-04T20:00:00+05:30 | BLOCKED | BLOCKED
SLOT-JAI-069 | 2026-08-04T20:00:00+05:30 | 2026-08-04T21:00:00+05:30 | BLOCKED | BLOCKED
SLOT-JAI-070 | 2026-08-04T21:00:00+05:30 | 2026-08-04T22:00:00+05:30 | BLOCKED | BLOCKED
```

## I01

Query: [queries/I01.sql](queries/I01.sql)

```sql
SELECT s.shipment_id,s.latest_eta_ts,v.effective_eta_ts,v.eta_updated_at FROM shipments s JOIN v_latest_eta v USING(shipment_id) WHERE s.latest_eta_ts IS NOT NULL AND julianday(s.latest_eta_ts)<>julianday(v.effective_eta_ts) ORDER BY s.shipment_id;
```

0 row(s):

```text
shipment_id | latest_eta_ts | effective_eta_ts | eta_updated_at
```

## I02

Query: [queries/I02.sql](queries/I02.sql)

```sql
SELECT s.shipment_id,s.current_status,a.appointment_id,a.appointment_status FROM shipments s JOIN appointments a USING(shipment_id) WHERE s.current_status='CANCELLED' AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS');
```

0 row(s):

```text
shipment_id | current_status | appointment_id | appointment_status
```

## I03

Query: [queries/I03.sql](queries/I03.sql)

```sql
SELECT s.shipment_id,s.current_status,a.appointment_id,a.appointment_status FROM shipments s LEFT JOIN facility_checkins c USING(shipment_id) LEFT JOIN appointments a USING(shipment_id) WHERE (s.current_status='COMPLETED' OR a.appointment_status='COMPLETED') AND c.checkin_id IS NULL;
```

0 row(s):

```text
shipment_id | current_status | appointment_id | appointment_status
```

## I04

Query: [queries/I04.sql](queries/I04.sql)

```sql
SELECT sl.slot_id, sl.slot_start_ts, sl.slot_end_ts, sl.slot_status, e.dock_event_id,e.event_type,e.event_start_ts,e.event_end_ts, v.availability_status FROM appointment_slots sl JOIN dock_status_events e ON e.dock_id=sl.dock_id AND julianday(sl.slot_start_ts)<coalesce(julianday(e.event_end_ts),1e20) AND julianday(sl.slot_end_ts)>julianday(e.event_start_ts) JOIN v_slot_availability v USING(slot_id) WHERE sl.slot_status='OPEN' AND e.event_type IN ('BREAKDOWN','MAINTENANCE','MANUAL_BLOCK','CAPACITY_REDUCTION') ORDER BY sl.slot_id;
```

3 row(s):

```text
slot_id | slot_start_ts | slot_end_ts | slot_status | dock_event_id | event_type | event_start_ts | event_end_ts | availability_status
SLOT-JAI-015 | 2026-08-04T08:00:00+05:30 | 2026-08-04T09:00:00+05:30 | OPEN | DEVT003 | CAPACITY_REDUCTION | 2026-08-04T08:00:00+05:30 | 2026-08-04T09:20:00+05:30 | OCCUPIED
SLOT-JAI-016 | 2026-08-04T09:00:00+05:30 | 2026-08-04T10:00:00+05:30 | OPEN | DEVT003 | CAPACITY_REDUCTION | 2026-08-04T08:00:00+05:30 | 2026-08-04T09:20:00+05:30 | OCCUPIED
SLOT-JAI-030 | 2026-08-04T09:00:00+05:30 | 2026-08-04T10:00:00+05:30 | OPEN | DEVT001 | BREAKDOWN | 2026-08-04T09:15:00+05:30 | 2026-08-04T13:00:00+05:30 | OCCUPIED
```

## I05

Query: [queries/I05.sql](queries/I05.sql)

```sql
SELECT a.appointment_id,s.shipment_id,s.required_dock_type,s.temperature_control_required,s.load_weight_kg,d.dock_code,d.dock_type,d.supports_refrigerated,d.max_vehicle_weight_kg FROM appointments a JOIN shipments s USING(shipment_id) JOIN appointment_slots sl USING(slot_id) JOIN docks d USING(dock_id) WHERE a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND ((s.temperature_control_required=1 AND d.supports_refrigerated=0) OR (s.load_weight_kg>25000 AND d.dock_type<>'HEAVY') OR s.load_weight_kg>d.max_vehicle_weight_kg OR (s.required_dock_type IN ('REEFER','HEAVY') AND s.required_dock_type<>d.dock_type)) ORDER BY a.appointment_id;
```

2 row(s):

```text
appointment_id | shipment_id | required_dock_type | temperature_control_required | load_weight_kg | dock_code | dock_type | supports_refrigerated | max_vehicle_weight_kg
APT1005 | SHP1005 | STANDARD | 0 | 20500 | D3 | STANDARD | 0 | 20000
APT1014A | SHP1014 | STANDARD | 0 | 21000 | D1 | STANDARD | 0 | 20000
```

## I06

Query: [queries/I06.sql](queries/I06.sql)

```sql
SELECT sl.slot_id,sl.slot_start_ts,sl.slot_status,r.rule_id,r.rule_value,v.availability_status FROM appointment_slots sl JOIN facility_rules r ON r.facility_id=sl.facility_id AND r.rule_type='LAST_NEW_START_TIME' AND r.active_flag=1 JOIN v_slot_availability v USING(slot_id) WHERE substr(sl.slot_start_ts,12,5)>r.rule_value AND sl.slot_status='OPEN' ORDER BY sl.slot_id;
```

0 row(s):

```text
slot_id | slot_start_ts | slot_status | rule_id | rule_value | availability_status
```

## I07

Query: [queries/I07.sql](queries/I07.sql)

```sql
SELECT contact_id,facility_id,contact_role,email,phone FROM facility_contacts WHERE active_flag=1 AND (email IS NULL OR trim(email)='');
```

1 row(s):

```text
contact_id | facility_id | contact_role | email | phone
CON005 | FAC-GGN-01 | NIGHT_SHIFT_COORDINATOR | NULL | +91-124-5001209
```

## I08

Query: [queries/I08.sql](queries/I08.sql)

```sql
SELECT operational_message_id,shipment_id,appointment_id,delivery_status,subject FROM operational_messages WHERE delivery_status IN ('FAILED','QUEUED','SENT') ORDER BY operational_message_id;
```

3 row(s):

```text
operational_message_id | shipment_id | appointment_id | delivery_status | subject
OM001 | SHP1014 | APT1014A | SENT | Urgent slot request for SHP1014
OM002 | SHP1013 | APT1013A | QUEUED | Slot confirmation request for SHP1013
OM004 | SHP1015 | APT1015A | FAILED | Reefer slot exception for SHP1015
```

## I09

Query: [queries/I09.sql](queries/I09.sql)

```sql
SELECT chat_message_id,thread_id,external_message_id,is_duplicate,message_ts,message_text FROM chat_messages WHERE is_duplicate=1 OR external_message_id IN (SELECT external_message_id FROM chat_messages WHERE external_message_id IS NOT NULL GROUP BY external_message_id HAVING count(*)>1) ORDER BY external_message_id,message_ts;
```

1 row(s):

```text
chat_message_id | thread_id | external_message_id | is_duplicate | message_ts | message_text
MSG015 | THR009 | wa-9009 | 1 | 2026-08-04T09:35:02+05:30 | Traffic after Shahpura. Reaching around 11:20. Any slot after 12?
```

## I10

Query: [queries/I10.sql](queries/I10.sql)

```sql
SELECT t.thread_id,t.driver_id,t.shipment_id,t.thread_status,m.chat_message_id,m.message_text FROM chat_threads t JOIN chat_messages m USING(thread_id) WHERE t.shipment_id IS NULL ORDER BY t.thread_id,m.message_ts;
```

2 row(s):

```text
thread_id | driver_id | shipment_id | thread_status | chat_message_id | message_text
THR010 | DRV004 | NULL | WAITING_FOR_DRIVER | MSG016 | I will be late by 45 minutes.
THR010 | DRV004 | NULL | WAITING_FOR_DRIVER | MSG017 | You have two shipments assigned today. Are you referring to ORD-260804-004 or the later ORD-260804-020?
```

## I11

Query: [queries/I11.sql](queries/I11.sql)

```sql
SELECT a.driver_id,a.shipment_id,a.current_status,a.destination_facility_id,a.vehicle_id,b.shipment_id,b.current_status,b.destination_facility_id,b.vehicle_id FROM shipments a JOIN shipments b ON a.driver_id=b.driver_id AND a.shipment_id<b.shipment_id WHERE a.current_status NOT IN ('COMPLETED','CANCELLED') AND b.current_status NOT IN ('COMPLETED','CANCELLED') ORDER BY a.driver_id;
```

4 row(s):

```text
driver_id | shipment_id | current_status | destination_facility_id | vehicle_id | shipment_id | current_status | destination_facility_id | vehicle_id
DRV003 | SHP1003 | WAITING | FAC-JAI-01 | VEH003 | SHP1018 | ASSIGNED | FAC-JAI-01 | VEH003
DRV004 | SHP1004 | WAITING | FAC-JAI-01 | VEH004 | SHP1020 | ASSIGNED | FAC-JAI-01 | VEH004
DRV006 | SHP1006 | IN_TRANSIT | FAC-JAI-01 | VEH015 | SHP1021 | ASSIGNED | FAC-GGN-01 | VEH015
DRV007 | SHP1007 | IN_TRANSIT | FAC-JAI-01 | VEH008 | SHP1016 | IN_TRANSIT | FAC-JAI-01 | VEH007
```

## I12

Query: [queries/I12.sql](queries/I12.sql)

```sql
SELECT a.appointment_id,a.shipment_id,a.appointment_status,a.booked_at,a.updated_at,a.confirmed_at,sl.slot_start_ts FROM appointments a JOIN appointment_slots sl USING(slot_id) WHERE a.appointment_status='PENDING_CONFIRMATION' ORDER BY a.appointment_id;
```

2 row(s):

```text
appointment_id | shipment_id | appointment_status | booked_at | updated_at | confirmed_at | slot_start_ts
APT1013A | SHP1013 | PENDING_CONFIRMATION | 2026-08-04T09:32:00+05:30 | 2026-08-04T09:32:00+05:30 | NULL | 2026-08-04T11:00:00+05:30
APT1014A | SHP1014 | PENDING_CONFIRMATION | 2026-08-04T09:52:00+05:30 | 2026-08-04T09:52:00+05:30 | NULL | 2026-08-04T11:00:00+05:30
```

## I13

Query: [queries/I13.sql](queries/I13.sql)

```sql
SELECT a.appointment_id,a.shipment_id,s.expected_unload_min,sl.slot_id,sl.slot_start_ts,sl.slot_end_ts,round((julianday(sl.slot_end_ts)-julianday(sl.slot_start_ts))*1440) slot_minutes FROM appointments a JOIN shipments s USING(shipment_id) JOIN appointment_slots sl USING(slot_id) WHERE a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND (julianday(sl.slot_end_ts)-julianday(sl.slot_start_ts))*1440+0.01<s.expected_unload_min ORDER BY a.appointment_id;
```

4 row(s):

```text
appointment_id | shipment_id | expected_unload_min | slot_id | slot_start_ts | slot_end_ts | slot_minutes
APT1002 | SHP1002 | 70 | SLOT-JAI-015 | 2026-08-04T08:00:00+05:30 | 2026-08-04T09:00:00+05:30 | 60.0
APT1005 | SHP1005 | 75 | SLOT-JAI-030 | 2026-08-04T09:00:00+05:30 | 2026-08-04T10:00:00+05:30 | 60.0
APT1009 | SHP1009 | 75 | SLOT-JAI-046 | 2026-08-04T11:00:00+05:30 | 2026-08-04T12:00:00+05:30 | 60.0
APT1014A | SHP1014 | 75 | SLOT-JAI-004 | 2026-08-04T11:00:00+05:30 | 2026-08-04T12:00:00+05:30 | 60.0
```

## I14

Query: [queries/I14.sql](queries/I14.sql)

```sql
SELECT a.slot_id,a.dock_id,a.slot_start_ts,a.slot_end_ts,b.slot_id,b.slot_start_ts,b.slot_end_ts FROM appointment_slots a JOIN appointment_slots b ON a.dock_id=b.dock_id AND a.slot_id<b.slot_id AND julianday(a.slot_start_ts)<julianday(b.slot_end_ts) AND julianday(b.slot_start_ts)<julianday(a.slot_end_ts) ORDER BY a.slot_id,b.slot_id;
```

0 row(s):

```text
slot_id | dock_id | slot_start_ts | slot_end_ts | slot_id | slot_start_ts | slot_end_ts
```

## I15

Query: [queries/I15.sql](queries/I15.sql)

```sql
SELECT name,sql FROM sqlite_master WHERE type='index' AND name IN ('ux_active_appointment_per_slot','ux_current_active_appointment_per_shipment') ORDER BY name;
```

2 row(s):

```text
name | sql
ux_active_appointment_per_slot | CREATE UNIQUE INDEX ux_active_appointment_per_slot\nON appointments(slot_id)\nWHERE appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
ux_current_active_appointment_per_shipment | CREATE UNIQUE INDEX ux_current_active_appointment_per_shipment\nON appointments(shipment_id)\nWHERE is_current = 1\n  AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
```

## I16

Query: [queries/I16.sql](queries/I16.sql)

```sql
SELECT s.shipment_id,s.vehicle_id,s.load_weight_kg,v.capacity_kg,s.carrier_id shipment_carrier,v.carrier_id vehicle_carrier FROM shipments s JOIN vehicles v USING(vehicle_id) WHERE s.load_weight_kg>v.capacity_kg OR s.carrier_id<>v.carrier_id ORDER BY s.shipment_id;
```

0 row(s):

```text
shipment_id | vehicle_id | load_weight_kg | capacity_kg | shipment_carrier | vehicle_carrier
```

## I17

Query: [queries/I17.sql](queries/I17.sql)

```sql
SELECT a.appointment_id,a.shipment_id,a.appointment_status,sl.slot_start_ts,v.effective_eta_ts FROM appointments a JOIN appointment_slots sl USING(slot_id) JOIN v_latest_eta v USING(shipment_id) WHERE a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED') AND julianday(v.effective_eta_ts)>julianday(sl.slot_end_ts) ORDER BY a.appointment_id;
```

2 row(s):

```text
appointment_id | shipment_id | appointment_status | slot_start_ts | effective_eta_ts
APT1006 | SHP1006 | CONFIRMED | 2026-08-04T10:00:00+05:30 | 2026-08-04T11:20:00+05:30
APT1015A | SHP1015 | CONFIRMED | 2026-08-04T17:00:00+05:30 | 2026-08-04T18:30:00+05:30
```

## I18

Query: [queries/I18.sql](queries/I18.sql)

```sql
SELECT a.appointment_id,a.shipment_id,a.appointment_status,sl.slot_id,sl.slot_status,sl.block_reason FROM appointments a JOIN appointment_slots sl USING(slot_id) WHERE a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND sl.slot_status<>'OPEN' ORDER BY a.appointment_id;
```

0 row(s):

```text
appointment_id | shipment_id | appointment_status | slot_id | slot_status | block_reason
```

## I19

Query: [queries/I19.sql](queries/I19.sql)

```sql
WITH events AS (
  SELECT 'shipments.actual_departure_ts' AS source, actual_departure_ts AS ts FROM shipments WHERE actual_departure_ts IS NOT NULL
  UNION ALL SELECT 'shipments.created_at' AS source, created_at AS ts FROM shipments WHERE created_at IS NOT NULL
  UNION ALL SELECT 'shipments.updated_at' AS source, updated_at AS ts FROM shipments WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'appointments.booked_at' AS source, booked_at AS ts FROM appointments WHERE booked_at IS NOT NULL
  UNION ALL SELECT 'appointments.confirmed_at' AS source, confirmed_at AS ts FROM appointments WHERE confirmed_at IS NOT NULL
  UNION ALL SELECT 'appointments.cancelled_at' AS source, cancelled_at AS ts FROM appointments WHERE cancelled_at IS NOT NULL
  UNION ALL SELECT 'appointments.updated_at' AS source, updated_at AS ts FROM appointments WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'appointment_slots.created_at' AS source, created_at AS ts FROM appointment_slots WHERE created_at IS NOT NULL
  UNION ALL SELECT 'dock_status_events.created_at' AS source, created_at AS ts FROM dock_status_events WHERE created_at IS NOT NULL
  UNION ALL SELECT 'facility_checkins.gate_in_ts' AS source, gate_in_ts AS ts FROM facility_checkins WHERE gate_in_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.yard_queue_enter_ts' AS source, yard_queue_enter_ts AS ts FROM facility_checkins WHERE yard_queue_enter_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.dock_in_ts' AS source, dock_in_ts AS ts FROM facility_checkins WHERE dock_in_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.unload_start_ts' AS source, unload_start_ts AS ts FROM facility_checkins WHERE unload_start_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.unload_end_ts' AS source, unload_end_ts AS ts FROM facility_checkins WHERE unload_end_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.gate_out_ts' AS source, gate_out_ts AS ts FROM facility_checkins WHERE gate_out_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.updated_at' AS source, updated_at AS ts FROM facility_checkins WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'chat_threads.opened_at' AS source, opened_at AS ts FROM chat_threads WHERE opened_at IS NOT NULL
  UNION ALL SELECT 'chat_threads.closed_at' AS source, closed_at AS ts FROM chat_threads WHERE closed_at IS NOT NULL
  UNION ALL SELECT 'chat_messages.message_ts' AS source, message_ts AS ts FROM chat_messages WHERE message_ts IS NOT NULL
  UNION ALL SELECT 'driver_exceptions.reported_at' AS source, reported_at AS ts FROM driver_exceptions WHERE reported_at IS NOT NULL
  UNION ALL SELECT 'eta_updates.created_at' AS source, created_at AS ts FROM eta_updates WHERE created_at IS NOT NULL
  UNION ALL SELECT 'operational_messages.sent_at' AS source, sent_at AS ts FROM operational_messages WHERE sent_at IS NOT NULL
) SELECT source,ts FROM events WHERE julianday(ts) IS NULL OR length(ts)<>25 OR substr(ts,20,6)<>'+05:30' ORDER BY source,ts;
```

0 row(s):

```text
source | ts
```

## I20

Query: [queries/I20.sql](queries/I20.sql)

```sql
SELECT a.appointment_id,s.shipment_id,sl.slot_start_ts,sl.slot_end_ts,v.effective_eta_ts,s.expected_unload_min,round((julianday(sl.slot_end_ts)-julianday(v.effective_eta_ts))*1440) minutes_after_eta FROM appointments a JOIN shipments s USING(shipment_id) JOIN appointment_slots sl USING(slot_id) JOIN v_latest_eta v USING(shipment_id) WHERE a.appointment_status IN ('CONFIRMED','PENDING_CONFIRMATION') AND julianday(v.effective_eta_ts)>=julianday(sl.slot_start_ts) AND julianday(v.effective_eta_ts)<julianday(sl.slot_end_ts) AND (julianday(sl.slot_end_ts)-julianday(v.effective_eta_ts))*1440+0.01<s.expected_unload_min ORDER BY a.appointment_id;
```

4 row(s):

```text
appointment_id | shipment_id | slot_start_ts | slot_end_ts | effective_eta_ts | expected_unload_min | minutes_after_eta
APT1004 | SHP1004 | 2026-08-04T09:00:00+05:30 | 2026-08-04T10:00:00+05:30 | 2026-08-04T09:20:00+05:30 | 60 | 40.0
APT1005 | SHP1005 | 2026-08-04T09:00:00+05:30 | 2026-08-04T10:00:00+05:30 | 2026-08-04T09:05:00+05:30 | 75 | 55.0
APT1014A | SHP1014 | 2026-08-04T11:00:00+05:30 | 2026-08-04T12:00:00+05:30 | 2026-08-04T11:25:00+05:30 | 75 | 35.0
APT1017 | SHP1017 | 2026-08-04T12:00:00+05:30 | 2026-08-04T13:00:00+05:30 | 2026-08-04T12:45:00+05:30 | 50 | 15.0
```

## I21

Query: [queries/I21.sql](queries/I21.sql)

```sql
SELECT s.shipment_id,s.current_status,a.appointment_id,a.appointment_status,sl.slot_end_ts FROM shipments s JOIN appointments a USING(shipment_id) JOIN appointment_slots sl USING(slot_id) WHERE s.current_status NOT IN ('COMPLETED','CANCELLED') AND a.is_current=1 AND a.appointment_status IN ('CONFIRMED','PENDING_CONFIRMATION','IN_PROGRESS') AND julianday(sl.slot_end_ts)<julianday('2026-08-04T16:30:00+05:30') ORDER BY sl.slot_end_ts;
```

12 row(s):

```text
shipment_id | current_status | appointment_id | appointment_status | slot_end_ts
SHP1002 | IN_DOCK | APT1002 | IN_PROGRESS | 2026-08-04T09:00:00+05:30
SHP1003 | WAITING | APT1003 | CONFIRMED | 2026-08-04T10:00:00+05:30
SHP1004 | WAITING | APT1004 | CONFIRMED | 2026-08-04T10:00:00+05:30
SHP1005 | WAITING | APT1005 | CONFIRMED | 2026-08-04T10:00:00+05:30
SHP1006 | IN_TRANSIT | APT1006 | CONFIRMED | 2026-08-04T11:00:00+05:30
SHP1007 | IN_TRANSIT | APT1007 | CONFIRMED | 2026-08-04T11:00:00+05:30
SHP1009 | IN_TRANSIT | APT1009 | CONFIRMED | 2026-08-04T12:00:00+05:30
SHP1010 | IN_TRANSIT | APT1010 | CONFIRMED | 2026-08-04T12:00:00+05:30
SHP1013 | IN_TRANSIT | APT1013A | PENDING_CONFIRMATION | 2026-08-04T12:00:00+05:30
SHP1014 | IN_TRANSIT | APT1014A | PENDING_CONFIRMATION | 2026-08-04T12:00:00+05:30
SHP1011 | IN_TRANSIT | APT1011 | CONFIRMED | 2026-08-04T12:30:00+05:30
SHP1017 | IN_TRANSIT | APT1017 | CONFIRMED | 2026-08-04T13:00:00+05:30
```

## I22

Query: [queries/I22.sql](queries/I22.sql)

```sql
SELECT s.shipment_id,s.current_status,s.driver_id,s.vehicle_id FROM shipments s LEFT JOIN appointments a ON a.shipment_id=s.shipment_id AND a.is_current=1 AND a.appointment_status IN ('CONFIRMED','PENDING_CONFIRMATION','IN_PROGRESS') WHERE s.current_status IN ('ASSIGNED','IN_TRANSIT','WAITING','AT_GATE','IN_DOCK') AND a.appointment_id IS NULL ORDER BY s.shipment_id;
```

4 row(s):

```text
shipment_id | current_status | driver_id | vehicle_id
SHP1012 | IN_TRANSIT | DRV012 | VEH012
SHP1016 | IN_TRANSIT | DRV007 | VEH007
SHP1018 | ASSIGNED | DRV003 | VEH003
SHP1021 | ASSIGNED | DRV006 | VEH015
```
