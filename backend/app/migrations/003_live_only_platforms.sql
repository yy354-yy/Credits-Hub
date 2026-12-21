-- M18: the backend is live-only. Platforms without a real adapter keep their
-- catalog row (accounts stay readable) but can no longer advertise capability
-- or be enabled for automation. This is a data update, not a schema change.
UPDATE platforms
SET capability_json = '[]', live_enabled = 0
WHERE id <> 'workbuddy_cn' AND manual_only = 0;
