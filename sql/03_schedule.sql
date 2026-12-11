CREATE TABLE IF NOT EXISTS courses (
    id SERIAL PRIMARY KEY,
    course_code VARCHAR(50) UNIQUE NOT NULL,
    course_name VARCHAR(100) NOT NULL,
    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credits INTEGER NOT NULL CHECK (credits BETWEEN 1 AND 6),
    required_type VARCHAR(20) NOT NULL CHECK (required_type IN ('required', 'elective')),
    preferred_room VARCHAR(50) DEFAULT '',
    assigned_room VARCHAR(50) DEFAULT '',
    day_of_week INTEGER NOT NULL CHECK (day_of_week BETWEEN 1 AND 5),
    start_period INTEGER NOT NULL CHECK (start_period BETWEEN 1 AND 15),
    end_period INTEGER NOT NULL CHECK (end_period BETWEEN 1 AND 15),
    status VARCHAR(20) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CHECK (end_period >= start_period)
);
