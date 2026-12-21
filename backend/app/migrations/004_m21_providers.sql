-- M21: real login + check-in for Qoder CN, TRAE CN and MiniMax Code.
-- Adds the login method to platform metadata and to one-shot login sessions.
ALTER TABLE platforms ADD COLUMN login_methods_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE auth_sessions ADD COLUMN method TEXT;
ALTER TABLE auth_sessions ADD COLUMN user_code TEXT;
ALTER TABLE auth_sessions ADD COLUMN verify_url TEXT;

UPDATE platforms
SET login_methods_json = '["QR"]'
WHERE id = 'workbuddy_cn';

UPDATE platforms
SET login_methods_json = '["PAT","IMPORT"]',
    capability_json = '["CHECKIN_STATUS","CHECKIN_CLAIM","VALIDATE"]',
    evidence = 'LIVE',
    -- Platform approval stays closed until a real credential is verified.
    live_enabled = 0,
    manual_only = 0
WHERE id = 'qoder_cn';

-- TRAE is documented as DEVICE_CODE in the M21 contract, but no reference
-- implements a TRAE device-code endpoint; the desktop login-state import is
-- wired instead and reported to the controller.
UPDATE platforms
SET login_methods_json = '["IMPORT"]',
    capability_json = '["CHECKIN_STATUS","CHECKIN_CLAIM","VALIDATE"]',
    evidence = 'LIVE',
    live_enabled = 0,
    manual_only = 0
WHERE id = 'trae_cn';

-- Red line: MiniMax stays validation-only (no reverse-engineered
-- signature, no claim, no balance read).
UPDATE platforms
SET login_methods_json = '["IMPORT"]',
    capability_json = '["VALIDATE"]',
    evidence = 'LIVE',
    live_enabled = 0,
    manual_only = 0
WHERE id = 'minimax_cn';

UPDATE auth_sessions
SET method = 'QR'
WHERE platform_id = 'workbuddy_cn' AND method IS NULL;

-- Real platforms must not keep the old SYNTHETIC evidence label or an empty
-- capability list: the frontend shows both verbatim.
UPDATE platforms
SET login_methods_json = '["QR"]',
    capability_json = '["BALANCE_READ","CHECKIN_STATUS","CHECKIN_CLAIM","VALIDATE"]',
    evidence = 'LIVE',
    live_enabled = 1,
    manual_only = 0
WHERE id = 'workbuddy_cn';

UPDATE platforms
SET evidence = 'NOT_INTEGRATED',
    capability_json = '[]',
    live_enabled = 0,
    login_methods_json = '[]'
WHERE id IN ('lobsterai');

UPDATE platforms
SET evidence = 'MANUAL_ONLY',
    capability_json = '["MANUAL_ONLY"]',
    live_enabled = 0,
    manual_only = 1,
    login_methods_json = '[]'
WHERE id IN ('qwen_office', 'codearts_doer', 'doubao_work');
