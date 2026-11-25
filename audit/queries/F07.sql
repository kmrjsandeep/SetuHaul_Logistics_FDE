SELECT eta_update_id,shipment_id,declared_eta_ts,confidence_code,created_at FROM eta_updates WHERE shipment_id IN ('SHP1006','SHP1013','SHP1015','SHP1017') ORDER BY shipment_id,created_at;
