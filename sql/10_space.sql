-- 模組一：管院空間資料表（可重複執行）
-- 模組二、三請用 spaces.id 當外鍵：space_id INTEGER REFERENCES spaces(id)
--
-- 已經跑過舊版的人：下面的 ALTER TABLE 會補上新欄位，直接再執行一次即可。

CREATE TABLE IF NOT EXISTS spaces (
    id SERIAL PRIMARY KEY,
    code VARCHAR(30) NOT NULL UNIQUE,          -- 教室編號，例如 M101
    name VARCHAR(100) NOT NULL,
    floor VARCHAR(10) NOT NULL,                -- 例如 1F、2F（對應平面圖檔名）
    capacity INTEGER CHECK (capacity IS NULL OR capacity >= 0),
    description TEXT,
    equipment TEXT,                            -- 設備說明（純文字）
    map_x NUMERIC(5,2) CHECK (map_x IS NULL OR map_x BETWEEN 0 AND 100),  -- 平面圖位置（%）
    map_y NUMERIC(5,2) CHECK (map_y IS NULL OR map_y BETWEEN 0 AND 100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 新增欄位（IF NOT EXISTS：舊表會補上，新表會略過，不會與模組二衝突）
ALTER TABLE spaces ADD COLUMN IF NOT EXISTS equipment TEXT;
ALTER TABLE spaces ADD COLUMN IF NOT EXISTS map_x NUMERIC(5,2) CHECK (map_x IS NULL OR map_x BETWEEN 0 AND 100);
ALTER TABLE spaces ADD COLUMN IF NOT EXISTS map_y NUMERIC(5,2) CHECK (map_y IS NULL OR map_y BETWEEN 0 AND 100);
ALTER TABLE spaces ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE spaces ADD COLUMN IF NOT EXISTS building VARCHAR(50) NOT NULL DEFAULT '管院';
ALTER TABLE spaces ADD COLUMN IF NOT EXISTS space_type VARCHAR(30) NOT NULL DEFAULT 'classroom';
ALTER TABLE spaces ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE spaces ADD COLUMN IF NOT EXISTS panorama_url TEXT;   -- 360 全景圖路徑（/static/... 或 https://...）

CREATE INDEX IF NOT EXISTS idx_spaces_floor ON spaces(floor);

-- 測試資料（教室名稱與人數為示意，之後請換成真實資料）
INSERT INTO spaces (code, name, floor, capacity, description, equipment, building, space_type)
VALUES
    ('M101', '管院 101 教室', '1F', 60, '一般講授教室。', '投影機、麥克風、冷氣', '管院', 'classroom'),
    ('M102', '管院 102 教室', '1F', 45, '一般講授教室。', '投影機、冷氣', '管院', 'classroom'),
    ('M201', '管院 201 教室', '2F', 80, '階梯教室。', '投影機、麥克風、錄影設備', '管院', 'classroom'),
    ('M202', '管院 202 電腦教室', '2F', 40, '電腦教室，每人一台電腦。', '電腦 40 台、投影機', '管院', 'lab'),
    ('M301', '管院 301 會議室', '3F', 20, '小型會議室。', '電視螢幕、白板', '管院', 'meeting_room')
ON CONFLICT (code) DO NOTHING;
