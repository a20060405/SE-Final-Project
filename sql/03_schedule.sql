DROP TABLE IF EXISTS final_schedules CASCADE;
DROP TABLE IF EXISTS course_wishes CASCADE;
DROP TABLE IF EXISTS courses CASCADE;

CREATE TABLE courses (
    id SERIAL PRIMARY KEY,
    course_code VARCHAR(20) NOT NULL UNIQUE,
    course_name VARCHAR(100) NOT NULL,
    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credits INTEGER NOT NULL DEFAULT 3,
    required_type VARCHAR(20) NOT NULL DEFAULT 'required'
        CHECK (required_type IN ('required', 'elective')),
    preferred_room VARCHAR(50) NOT NULL DEFAULT '',
    assigned_room VARCHAR(50) NOT NULL DEFAULT '',
    day_of_week INTEGER NOT NULL CHECK (day_of_week BETWEEN 1 AND 7),
    start_period INTEGER NOT NULL CHECK (start_period BETWEEN 1 AND 14),
    end_period INTEGER NOT NULL CHECK (end_period BETWEEN 1 AND 14),
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (end_period >= start_period)
);
