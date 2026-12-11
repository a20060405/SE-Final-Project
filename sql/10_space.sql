-- 模組一：管院空間資料表
-- 模組二、三請用 spaces.id 當外鍵：space_id INTEGER REFERENCES spaces(id)

CREATE TABLE IF NOT EXISTS spaces (
    id SERIAL PRIMARY KEY,
    code VARCHAR(30) NOT NULL UNIQUE,          -- 教室編號，例如 管一 101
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

CREATE INDEX IF NOT EXISTS idx_spaces_floor ON spaces(floor);
