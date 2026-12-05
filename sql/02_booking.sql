-- 模組 2：空間／物品預約借用模組資料表與測試資料
-- 整合說明：
-- 1. users 資料表沿用 00_core.sql
-- 2. spaces 資料表預留給模組 1（空間查詢）共用，使用 CREATE TABLE IF NOT EXISTS 避免衝突
-- 3. schedules 資料表為模組 3（排課）預留整合介面，若模組 3 尚未建立則不強制依賴

-- ==========================
-- 1. 空間／教室資料表 (與模組 1 共用)
-- ==========================
CREATE TABLE IF NOT EXISTS spaces (
    id SERIAL PRIMARY KEY,
    code VARCHAR(30) NOT NULL UNIQUE,           -- 空間編號，例如 CM201, CM302
    name VARCHAR(100) NOT NULL,                 -- 空間名稱，例如 管院 201 教室
    building VARCHAR(100) NOT NULL DEFAULT '管理學院',
    floor VARCHAR(20) NOT NULL DEFAULT '2F',
    capacity INTEGER NOT NULL DEFAULT 40 CHECK (capacity > 0),
    space_type VARCHAR(30) NOT NULL DEFAULT 'classroom'
        CHECK (space_type IN ('classroom', 'lab', 'meeting_room', 'auditorium')),
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ==========================
-- 2. 可借用物品資料表
-- ==========================
CREATE TABLE IF NOT EXISTS items (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,          -- 物品名稱，例如 教室鑰匙、簡報筆、筆記型電腦
    category VARCHAR(50) NOT NULL DEFAULT 'equipment',
    total_quantity INTEGER NOT NULL DEFAULT 1 CHECK (total_quantity >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ==========================
-- 3. 空間／物品預約借用紀錄資料表
-- ==========================
CREATE TABLE IF NOT EXISTS bookings (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE RESTRICT,
    booking_date DATE NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    purpose TEXT NOT NULL,

    -- 完整狀態流程：
    -- pending (待審核) -> approved (審核通過) -> borrowed (已借出) -> returned (已歸還)
    -- pending (待審核) -> rejected (已退件)
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'borrowed', 'returned')),

    review_comment TEXT,
    reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at TIMESTAMPTZ,

    borrowed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    borrowed_at TIMESTAMPTZ,

    returned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    returned_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_booking_time_order CHECK (start_time < end_time)
);

CREATE INDEX IF NOT EXISTS idx_bookings_space_date_status
    ON bookings (space_id, booking_date, status);

CREATE INDEX IF NOT EXISTS idx_bookings_user_created
    ON bookings (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_bookings_status_date
    ON bookings (status, booking_date);

-- ==========================
-- 4. 預約與多項物品關聯資料表
-- ==========================
CREATE TABLE IF NOT EXISTS booking_items (
    id SERIAL PRIMARY KEY,
    booking_id INTEGER NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE RESTRICT,
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    UNIQUE (booking_id, item_id)
);

CREATE INDEX IF NOT EXISTS idx_booking_items_item_id
    ON booking_items (item_id);

-- ==========================
-- 5. 測試用空間及教室資料
-- ==========================
INSERT INTO spaces (code, name, building, floor, capacity, space_type, description)
VALUES
    ('CM201', '管院 201 階梯教室', '管理學院', '2F', 80, 'classroom', '配備雙投影機、無線麥克風與講桌電腦'),
    ('CM202', '管院 202 一般教室', '管理學院', '2F', 50, 'classroom', '標準教學教室，含白板與單槍投影機'),
    ('CM301', '管院 301 電腦實習室', '管理學院', '3F', 60, 'lab', '配備 60 台桌上型電腦與教學廣播系統'),
    ('CM305', '管院 305 個案研討室', '管理學院', '3F', 24, 'meeting_room', '小組討論桌椅配置，適合專題討論與會議'),
    ('CM401', '管院 401 國際會議廳', '管理學院', '4F', 120, 'auditorium', '大型演講廳，配備同步音響與錄播設備')
ON CONFLICT (code) DO NOTHING;

-- ==========================
-- 6. 測試用可借用物品資料
-- ==========================
INSERT INTO items (name, category, total_quantity, description)
VALUES
    ('教室鑰匙', 'key', 10, '各教室門禁與講桌鑰匙'),
    ('無線簡報筆', 'equipment', 5, '支援雷射筆與上下頁切換功能'),
    ('筆記型電腦', 'equipment', 3, 'Windows 筆電，含電源變壓器'),
    ('HDMI 轉接線', 'accessory', 6, 'Type-C / HDMI 轉接線組'),
    ('無線麥克風組', 'audio', 4, '含兩支手持麥克風與接收器')
ON CONFLICT (name) DO NOTHING;
