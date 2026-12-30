-- Apply outside a transaction. Concurrent builds permit ordinary table writes.
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_assets_hub_id_idx ON public.assets (hub_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_bookings_connecting_vehicle_id_idx ON public.bookings (connecting_vehicle_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_bookings_passenger_id_idx ON public.bookings (passenger_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_bookings_rebooked_to_vehicle_id_idx ON public.bookings (rebooked_to_vehicle_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_crew_assignments_vehicle_id_idx ON public.crew_assignments (vehicle_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_decisions_incident_id_idx ON public.decisions (incident_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_impacts_incident_id_idx ON public.impacts (incident_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_incidents_event_id_idx ON public.incidents (event_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_notifications_booking_id_idx ON public.notifications (booking_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_notifications_passenger_id_idx ON public.notifications (passenger_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_vehicles_asset_id_idx ON public.vehicles (asset_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_vehicles_from_hub_idx ON public.vehicles (from_hub);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_vehicles_to_hub_idx ON public.vehicles (to_hub);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_work_orders_asset_id_idx ON public.work_orders (asset_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_work_orders_incident_id_idx ON public.work_orders (incident_id);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_incidents_status_created_idx ON public.incidents (status,created_at DESC);
CREATE INDEX CONCURRENTLY IF NOT EXISTS syn_vehicles_schedule_idx ON public.vehicles (status,dep_at);
