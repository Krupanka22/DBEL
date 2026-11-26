CREATE TABLE IF NOT EXISTS Trains (
    train_id INTEGER PRIMARY KEY,
    train_number TEXT NOT NULL UNIQUE,
    train_name TEXT NOT NULL,
    source_station TEXT,
    destination_station TEXT,
    operational_status TEXT NOT NULL DEFAULT 'unknown'
        CHECK (operational_status IN ('active', 'inactive', 'unknown'))
);

CREATE TABLE IF NOT EXISTS Coaches (
    coach_id INTEGER PRIMARY KEY,
    train_id INTEGER NOT NULL REFERENCES Trains(train_id) ON DELETE RESTRICT,
    coach_number TEXT NOT NULL,
    coach_type TEXT,
    controller_id TEXT UNIQUE,
    serial_port TEXT,
    operational_status TEXT NOT NULL DEFAULT 'unknown'
        CHECK (operational_status IN ('active', 'inactive', 'unknown')),
    UNIQUE (train_id, coach_number)
);

CREATE TABLE IF NOT EXISTS Compartments (
    compartment_id INTEGER PRIMARY KEY,
    coach_id INTEGER NOT NULL REFERENCES Coaches(coach_id) ON DELETE RESTRICT,
    compartment_number INTEGER NOT NULL,
    compartment_type TEXT,
    monitoring_status TEXT NOT NULL DEFAULT 'active'
        CHECK (monitoring_status IN ('active', 'inactive', 'unknown')),
    UNIQUE (coach_id, compartment_number)
);

CREATE TABLE IF NOT EXISTS Sensors (
    sensor_id INTEGER PRIMARY KEY,
    compartment_id INTEGER NOT NULL REFERENCES Compartments(compartment_id) ON DELETE RESTRICT,
    sensor_name TEXT NOT NULL,
    sensor_type TEXT NOT NULL,
    measurement_unit TEXT,
    minimum_valid_value REAL,
    maximum_valid_value REAL,
    warning_threshold REAL,
    critical_threshold REAL,
    sampling_interval_ms INTEGER CHECK (sampling_interval_ms IS NULL OR sampling_interval_ms > 0),
    installation_date TEXT,
    UNIQUE (compartment_id, sensor_name)
);

CREATE TABLE IF NOT EXISTS Incidents (
    incident_id INTEGER PRIMARY KEY,
    compartment_id INTEGER NOT NULL REFERENCES Compartments(compartment_id) ON DELETE RESTRICT,
    incident_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'HIGH', 'CRITICAL')),
    started_at TEXT NOT NULL,
    ended_at TEXT,
    probable_cause TEXT,
    incident_status TEXT NOT NULL DEFAULT 'open'
        CHECK (incident_status IN ('open', 'resolved', 'investigating')),
    recommended_action TEXT
);

CREATE TABLE IF NOT EXISTS Events (
    event_id INTEGER PRIMARY KEY,
    compartment_id INTEGER NOT NULL REFERENCES Compartments(compartment_id) ON DELETE RESTRICT,
    sensor_id INTEGER REFERENCES Sensors(sensor_id) ON DELETE RESTRICT,
    incident_id INTEGER REFERENCES Incidents(incident_id) ON DELETE RESTRICT,
    source_event_id TEXT UNIQUE,
    event_type TEXT NOT NULL,
    previous_value REAL,
    current_value REAL,
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'HIGH', 'CRITICAL')),
    event_timestamp TEXT NOT NULL,
    description TEXT
);

CREATE TABLE IF NOT EXISTS Sensor_Readings (
    reading_id INTEGER PRIMARY KEY,
    sensor_id INTEGER NOT NULL REFERENCES Sensors(sensor_id) ON DELETE RESTRICT,
    sensor_value REAL NOT NULL,
    recorded_at TEXT NOT NULL,
    packet_sequence INTEGER,
    source_record_key TEXT NOT NULL UNIQUE,
    is_valid INTEGER NOT NULL CHECK (is_valid IN (0, 1))
);

CREATE TABLE IF NOT EXISTS Alerts (
    alert_id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES Events(event_id) ON DELETE RESTRICT,
    alert_message TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'HIGH', 'CRITICAL')),
    generated_at TEXT NOT NULL,
    acknowledged_at TEXT,
    resolved_at TEXT,
    alert_status TEXT NOT NULL DEFAULT 'active'
        CHECK (alert_status IN ('active', 'acknowledged', 'resolved'))
);

CREATE TABLE IF NOT EXISTS Sensor_Faults (
    fault_id INTEGER PRIMARY KEY,
    sensor_id INTEGER NOT NULL REFERENCES Sensors(sensor_id) ON DELETE RESTRICT,
    reading_id INTEGER REFERENCES Sensor_Readings(reading_id) ON DELETE RESTRICT,
    fault_type TEXT NOT NULL,
    detected_value REAL,
    expected_range TEXT,
    detected_at TEXT NOT NULL,
    resolved_at TEXT,
    fault_status TEXT NOT NULL DEFAULT 'open'
        CHECK (fault_status IN ('open', 'resolved', 'investigating')),
    fault_description TEXT
);

CREATE TABLE IF NOT EXISTS Recovery_Records (
    recovery_id INTEGER PRIMARY KEY,
    fault_id INTEGER NOT NULL REFERENCES Sensor_Faults(fault_id) ON DELETE RESTRICT,
    recovery_action TEXT NOT NULL,
    original_value REAL,
    recovered_value REAL,
    recovery_timestamp TEXT NOT NULL,
    recovery_status TEXT NOT NULL CHECK (recovery_status IN ('successful', 'failed', 'pending')),
    verification_result TEXT,
    recovery_description TEXT
);

CREATE INDEX IF NOT EXISTS idx_coaches_train ON Coaches(train_id);
CREATE INDEX IF NOT EXISTS idx_compartments_coach ON Compartments(coach_id);
CREATE INDEX IF NOT EXISTS idx_sensors_compartment ON Sensors(compartment_id);
CREATE INDEX IF NOT EXISTS idx_readings_sensor_time ON Sensor_Readings(sensor_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_events_compartment_time ON Events(compartment_id, event_timestamp);
CREATE INDEX IF NOT EXISTS idx_events_incident ON Events(incident_id);
CREATE INDEX IF NOT EXISTS idx_alerts_event_time ON Alerts(event_id, generated_at);
CREATE INDEX IF NOT EXISTS idx_faults_sensor_time ON Sensor_Faults(sensor_id, detected_at);
CREATE INDEX IF NOT EXISTS idx_recovery_fault ON Recovery_Records(fault_id);
