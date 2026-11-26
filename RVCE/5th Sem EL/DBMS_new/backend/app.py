import csv
import io
import json
import math
import os
import sqlite3
import tempfile
import threading
import time
import zipfile
from contextlib import closing
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from functools import wraps
from pathlib import Path

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DB_PATH = Path(os.getenv("RAIL_DB", str(ROOT / "data" / "railway.sqlite"))).resolve()
STATE_PATH = DB_PATH.with_suffix(".state.json")
TABLES = {
    "Trains": "train_id",
    "Coaches": "coach_id",
    "Compartments": "compartment_id",
    "Sensors": "sensor_id",
    "Sensor_Readings": "reading_id",
    "Events": "event_id",
    "Alerts": "alert_id",
    "Incidents": "incident_id",
    "Sensor_Faults": "fault_id",
    "Recovery_Records": "recovery_id",
}
GROUPS = {
    "Railway Infrastructure": ["Trains", "Coaches", "Compartments", "Sensors"],
    "Operational Data": ["Sensor_Readings", "Events", "Alerts", "Incidents"],
    "Fault and Recovery": ["Sensor_Faults", "Recovery_Records"],
}
SENSOR_FIELDS = {
    "temperature": ("Temperature", "temperature", "°C", -55, 125, 60, 80),
    "temperature_c": ("Temperature", "temperature", "°C", -55, 125, 60, 80),
    "temp": ("Temperature", "temperature", "°C", -55, 125, 60, 80),
    "temp_c": ("Temperature", "temperature", "°C", -55, 125, 60, 80),
    "smoke": ("Smoke", "smoke", "ADC", 0, 1023, None, None),
    "smoke_value": ("Smoke", "smoke", "ADC", 0, 1023, None, None),
    "mq2": ("MQ-2", "smoke", "ADC", 0, 1023, None, None),
    "mq_2": ("MQ-2", "smoke", "ADC", 0, 1023, None, None),
    "distance_cm": ("Ultrasonic", "distance", "cm", 2, 400, None, None),
    "distance": ("Ultrasonic", "distance", "cm", 2, 400, None, None),
    "chain_pulled": ("Emergency Button", "emergency_button", "binary", 0, 1, None, None),
    "emergency_button": ("Emergency Button", "emergency_button", "binary", 0, 1, None, None),
    "button_status": ("Emergency Button", "emergency_button", "binary", 0, 1, None, None),
    "door_status": ("Door Contact", "door", "binary", 0, 1, None, None),
    "door_state": ("Door Contact", "door", "binary", 0, 1, None, None),
    "door": ("Door Contact", "door", "binary", 0, 1, None, None),
}
SENSOR_FIELD_TYPES = {
    "temperature": "temperature",
    "smoke": "smoke",
    "distance": "distance",
    "emergency_button": "emergency_button",
    "door": "door",
}
app = FastAPI(title="Rail Observatory", version="1.0")
sync_stop = threading.Event()
sync_wake = threading.Event()
sync_thread = None
sync_status = {"connection": "Not configured", "last_sync": None, "error": None}
sync_lock = threading.Lock()
operation_lock = threading.RLock()


def serialized(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with operation_lock:
            return function(*args, **kwargs)
    return wrapped


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init_db():
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript((ROOT / "backend" / "schema.sql").read_text(encoding="utf-8"))


def read_state():
    if not STATE_PATH.exists():
        return {"tombstones": [], "interval_seconds": 5}
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Unable to read local import-protection state at {STATE_PATH}.") from exc
    state.setdefault("tombstones", [])
    state.setdefault("interval_seconds", 5)
    return state


def write_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, separators=(",", ":")), encoding="utf-8")
    temporary.replace(STATE_PATH)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def timestamp(value):
    if isinstance(value, (int, float)):
        if value > 100_000_000_000:
            value = value / 1000
        return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            return text
    return utc_now()


def key_name(value):
    return "".join(char for char in str(value).lower() if char.isalnum())


def get_value(payload, aliases):
    if not isinstance(payload, dict):
        return None
    fields = {key_name(key): value for key, value in payload.items()}
    for alias in aliases:
        if key_name(alias) in fields:
            return fields[key_name(alias)]
    return None


def mapping(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, list):
        return {str(index): item for index, item in enumerate(value) if item is not None}
    return {}


def numeric(value):
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
            return parsed if math.isfinite(parsed) else None
        except ValueError:
            return None
    return None


def source_severity(value):
    severity = str(value or "INFO").upper()
    return severity if severity in ("INFO", "WARNING", "HIGH", "CRITICAL") else "INFO"


def get_or_create_infrastructure(db, train_key, coach_key, train_data=None, coach_data=None):
    train_data = train_data if isinstance(train_data, dict) else {}
    coach_data = coach_data if isinstance(coach_data, dict) else {}
    train_number = str(get_value(train_data, ["train_number", "number", "id"]) or train_key)
    train_name = str(get_value(train_data, ["train_name", "name"]) or train_number)
    db.execute(
        """INSERT INTO Trains(train_number, train_name, source_station, destination_station)
           VALUES(?,?,?,?) ON CONFLICT(train_number) DO UPDATE SET
           train_name=excluded.train_name,
           source_station=coalesce(excluded.source_station, Trains.source_station),
           destination_station=coalesce(excluded.destination_station, Trains.destination_station)""",
        (train_number, train_name, get_value(train_data, ["source_station", "source"]),
         get_value(train_data, ["destination_station", "destination"])),
    )
    train_id = db.execute("SELECT train_id FROM Trains WHERE train_number=?", (train_number,)).fetchone()[0]
    coach_number = str(get_value(coach_data, ["coach_number", "number", "id"]) or coach_key)
    db.execute(
        """INSERT INTO Coaches(train_id, coach_number, coach_type, controller_id, serial_port)
           VALUES(?,?,?,?,?) ON CONFLICT(train_id, coach_number) DO UPDATE SET
           coach_type=coalesce(excluded.coach_type, Coaches.coach_type),
           controller_id=coalesce(excluded.controller_id, Coaches.controller_id),
           serial_port=coalesce(excluded.serial_port, Coaches.serial_port)""",
        (train_id, coach_number, get_value(coach_data, ["coach_type", "type"]),
         get_value(coach_data, ["controller_id"]), get_value(coach_data, ["serial_port"])),
    )
    coach_id = db.execute(
        "SELECT coach_id FROM Coaches WHERE train_id=? AND coach_number=?", (train_id, coach_number)
    ).fetchone()[0]
    db.execute(
        """INSERT INTO Compartments(coach_id, compartment_number)
           VALUES(?,1) ON CONFLICT(coach_id, compartment_number) DO NOTHING""",
        (coach_id,),
    )
    compartment_id = db.execute(
        "SELECT compartment_id FROM Compartments WHERE coach_id=? AND compartment_number=1",
        (coach_id,),
    ).fetchone()[0]
    return train_id, coach_id, compartment_id


def sensor_for_field(db, compartment_id, field):
    spec = SENSOR_FIELDS.get(key_name(field))
    if not spec:
        return None
    name, kind, unit, low, high, warning, critical = spec
    db.execute(
        """INSERT INTO Sensors(compartment_id, sensor_name, sensor_type, measurement_unit,
           minimum_valid_value, maximum_valid_value, warning_threshold, critical_threshold)
           VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(compartment_id, sensor_name) DO NOTHING""",
        (compartment_id, name, kind, unit, low, high, warning, critical),
    )
    return db.execute(
        "SELECT * FROM Sensors WHERE compartment_id=? AND sensor_name=?", (compartment_id, name)
    ).fetchone()


def incident_for_event(db, compartment_id, event_type, severity, event_time):
    active = severity in ("HIGH", "CRITICAL") or any(
        word in event_type.lower() for word in ("emergency", "smoke", "fire", "overheat", "chain pulled")
    )
    if not active:
        return None
    recent = db.execute(
        """SELECT incident_id FROM Incidents WHERE compartment_id=? AND incident_status='open'
           AND datetime(started_at) >= datetime(?, '-2 minutes') ORDER BY started_at DESC LIMIT 1""",
        (compartment_id, event_time),
    ).fetchone()
    if recent:
        return recent[0]
    db.execute(
        """INSERT INTO Incidents(compartment_id, incident_type, severity, started_at,
           probable_cause, incident_status) VALUES(?,?,?,?,?,'open')""",
        (compartment_id, event_type, severity, event_time, "Derived from a recorded Firebase event."),
    )
    return db.execute("SELECT last_insert_rowid()").fetchone()[0]


def record_event(db, compartment_id, event_type, event_time, source_id, severity="INFO",
                 sensor_id=None, previous_value=None, current_value=None, description=None):
    if source_id in read_state()["tombstones"]:
        return None
    severity = source_severity(severity)
    incident_id = incident_for_event(db, compartment_id, event_type, severity, event_time)
    db.execute(
        """INSERT OR IGNORE INTO Events(compartment_id, sensor_id, incident_id, source_event_id,
           event_type, previous_value, current_value, severity, event_timestamp, description)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (compartment_id, sensor_id, incident_id, source_id, event_type, previous_value,
         current_value, severity, event_time, description),
    )
    event = db.execute("SELECT event_id FROM Events WHERE source_event_id=?", (source_id,)).fetchone()
    if event and severity in ("WARNING", "HIGH", "CRITICAL"):
        db.execute(
            """INSERT OR IGNORE INTO Alerts(event_id, alert_message, severity, generated_at)
               VALUES(?,?,?,?)""",
            (event[0], description or event_type, severity, event_time),
        )
    return event[0] if event else None


def process_sensor(db, state, sensor, field, value, source_path, recorded_at, interval):
    if sensor["sensor_type"] in ("door", "emergency_button"):
        normalized = str(value).strip().lower()
        if normalized in ("open", "opened", "true", "1"):
            value = 1
        elif normalized in ("closed", "close", "false", "0", "released", "inactive"):
            value = 0
    parsed = numeric(value)
    if parsed is None:
        return
    slot = int(time.time() // interval)
    source_key = f"{source_path}|sensor:{sensor['sensor_id']}|{slot}"
    if source_key in state["tombstones"]:
        return
    valid = int(
        (sensor["minimum_valid_value"] is None or parsed >= sensor["minimum_valid_value"])
        and (sensor["maximum_valid_value"] is None or parsed <= sensor["maximum_valid_value"])
    )
    prior = db.execute(
        "SELECT sensor_value, is_valid FROM Sensor_Readings WHERE sensor_id=? ORDER BY reading_id DESC LIMIT 1",
        (sensor["sensor_id"],),
    ).fetchone()
    prior_valid = db.execute(
        "SELECT sensor_value FROM Sensor_Readings WHERE sensor_id=? AND is_valid=1 ORDER BY reading_id DESC LIMIT 1",
        (sensor["sensor_id"],),
    ).fetchone()
    inserted = db.execute(
        """INSERT OR IGNORE INTO Sensor_Readings(sensor_id, sensor_value, recorded_at,
           source_record_key, is_valid) VALUES(?,?,?,?,?)""",
        (sensor["sensor_id"], parsed, recorded_at, source_key, valid),
    )
    if not inserted.rowcount:
        return
    reading_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    if not valid:
        low, high = sensor["minimum_valid_value"], sensor["maximum_valid_value"]
        db.execute(
            """INSERT OR IGNORE INTO Sensor_Faults(sensor_id, reading_id, fault_type,
               detected_value, expected_range, detected_at, fault_description)
               VALUES(?,?,?,?,?,?,?)""",
            (sensor["sensor_id"], reading_id, "out_of_range", parsed, f"{low}..{high}",
             recorded_at, "Observed reading is outside the configured sensor range."),
        )
    elif prior and not prior["is_valid"]:
        unresolved = db.execute(
            "SELECT fault_id, detected_value FROM Sensor_Faults WHERE sensor_id=? AND fault_status='open' ORDER BY detected_at",
            (sensor["sensor_id"],),
        ).fetchall()
        for fault in unresolved:
            db.execute(
                "UPDATE Sensor_Faults SET fault_status='resolved', resolved_at=? WHERE fault_id=?",
                (recorded_at, fault["fault_id"]),
            )
            db.execute(
                """INSERT INTO Recovery_Records(fault_id, recovery_action, original_value,
                   recovered_value, recovery_timestamp, recovery_status, verification_result,
                   recovery_description) VALUES(?,?,?,?,?,'successful',?,?)""",
                (fault["fault_id"], "Observed valid sensor reading", fault["detected_value"],
                 parsed, recorded_at, "A subsequent measurement passed the configured range check.",
                 "Recorded measurements only; no sensor value was altered or fabricated."),
            )
    if valid and sensor["sensor_type"] == "temperature":
        threshold = sensor["warning_threshold"]
        above_now = threshold is not None and parsed >= threshold
        above_before = prior_valid and threshold is not None and prior_valid["sensor_value"] >= threshold
        if above_now != bool(above_before):
            event_type = "Temperature threshold exceeded" if above_now else "Temperature threshold restored"
            record_event(db, sensor["compartment_id"], event_type, recorded_at,
                         f"derived:{sensor['sensor_id']}:{source_key}",
                         "HIGH" if above_now else "INFO", sensor["sensor_id"],
                         prior_valid["sensor_value"] if prior_valid else None, parsed,
                         f"Measured {parsed:g} {sensor['measurement_unit'] or ''}; configured threshold {threshold:g}.")
    if valid and sensor["sensor_type"] in ("emergency_button", "door") and prior_valid and parsed != prior_valid["sensor_value"]:
        if sensor["sensor_type"] == "door":
            label = "Door opened" if parsed == 1 else "Door closed"
            severity = "WARNING" if parsed else "INFO"
        else:
            label = "Emergency chain pulled" if parsed == 1 else "Emergency chain released"
            severity = "CRITICAL" if parsed else "INFO"
        record_event(db, sensor["compartment_id"], label, recorded_at,
                     f"derived:{sensor['sensor_id']}:{source_key}", severity,
                     sensor["sensor_id"], prior_valid["sensor_value"], parsed,
                     "State transition observed in the live sensor value.")


@serialized
def process_firebase_tree(tree):
    if not isinstance(tree, dict):
        if tree is None:
            with sync_lock:
                sync_status.update(connection="Connected", last_sync=utc_now(), error=None)
            return
        raise ValueError("Firebase database root must be a JSON object or null.")
    state = read_state()
    interval = max(1, min(3600, int(state.get("interval_seconds", 5))))
    now = utc_now()
    unmatched_event_count = 0
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        trains = mapping(tree.get("trains"))
        for train_key, train_data in trains.items():
            if not isinstance(train_data, dict):
                continue
            live = mapping(train_data.get("live_data"))
            if live:
                for coach_key, coach_data in live.items():
                    if not isinstance(coach_data, dict):
                        continue
                    _, _, compartment_id = get_or_create_infrastructure(
                        db, train_key, coach_key, train_data, coach_data
                    )
                    payload = dict(coach_data)
                    if isinstance(coach_data.get("sensors"), dict):
                        payload.update(coach_data["sensors"])
                    for field, value in payload.items():
                        sensor = sensor_for_field(db, compartment_id, field)
                        if sensor:
                            process_sensor(db, state, sensor, field, value,
                                           f"/trains/{train_key}/live_data/{coach_key}",
                                           now, interval)
            events = mapping(train_data.get("events"))
            if events:
                for event_key, payload in events.items():
                    if not isinstance(payload, dict):
                        continue
                    coach_key = str(get_value(payload, ["coach", "coach_number", "coach_id"]) or "")
                    if not coach_key and isinstance(live, dict) and len(live) == 1:
                        coach_key = str(next(iter(live)))
                    if not coach_key:
                        unmatched_event_count += 1
                        continue
                    _, _, compartment_id = get_or_create_infrastructure(
                        db, train_key, coach_key, train_data,
                        live.get(coach_key, {}),
                    )
                    event_type = str(get_value(payload, ["event_type", "type", "name", "event"]) or "Firebase event")
                    recorded = timestamp(get_value(payload, ["event_timestamp", "timestamp", "time", "created_at"]))
                    source_id = f"/trains/{train_key}/events/{event_key}"
                    sensor_id = None
                    field_type = key_name(get_value(payload, ["sensor_type"]) or "")
                    if field_type in SENSOR_FIELD_TYPES:
                        field = next((name for name, spec in SENSOR_FIELDS.items() if spec[1] == field_type), None)
                        if field:
                            sensor = sensor_for_field(db, compartment_id, field)
                            sensor_id = sensor["sensor_id"] if sensor else None
                    record_event(
                        db, compartment_id, event_type, recorded, source_id,
                        source_severity(get_value(payload, ["severity", "level"])),
                        sensor_id, numeric(get_value(payload, ["previous_value", "previous"])),
                        numeric(get_value(payload, ["current_value", "value", "sensor_value"])),
                        str(get_value(payload, ["description", "message"]) or event_type),
                    )
    with sync_lock:
        message = f"Skipped {unmatched_event_count} event(s) without a coach association." if unmatched_event_count else None
        sync_status.update(connection="Connected", last_sync=now, error=message)


def firebase_worker():
    url = os.getenv("FIREBASE_DATABASE_URL", "").strip()
    if not url:
        with sync_lock:
            sync_status["connection"] = "Not configured"
        return
    if not url.lower().startswith("https://"):
        with sync_lock:
            sync_status.update(connection="Invalid configuration", error="Firebase URL must use HTTPS.")
        return
    endpoint = url.rstrip("/")
    if not endpoint.endswith(".json"):
        endpoint += "/.json"
    while not sync_stop.is_set():
        try:
            response = requests.get(endpoint, timeout=15)
            response.raise_for_status()
            process_firebase_tree(response.json())
        except (requests.RequestException, ValueError, sqlite3.Error, RuntimeError) as exc:
            with sync_lock:
                sync_status.update(connection="Disconnected", error=str(exc))
        interval = int(read_state().get("interval_seconds", 5))
        sync_wake.wait(max(1, min(3600, interval)))
        sync_wake.clear()


@app.on_event("startup")
def startup():
    init_db()
    sync_stop.clear()
    sync_wake.clear()
    global sync_thread
    sync_thread = threading.Thread(target=firebase_worker, name="firebase-reader", daemon=True)
    sync_thread.start()


@app.on_event("shutdown")
def shutdown():
    sync_stop.set()
    sync_wake.set()
    if sync_thread:
        sync_thread.join(timeout=3)


def table_columns(db, table):
    return [dict(row) for row in db.execute(f'PRAGMA table_info("{table}")')]


def foreign_keys(db, table):
    return [dict(row) for row in db.execute(f'PRAGMA foreign_key_list("{table}")')]


@app.get("/api/status")
def status():
    with connect() as db:
        counts = {table: db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] for table in TABLES}
        latest = db.execute("SELECT max(recorded_at) FROM Sensor_Readings").fetchone()[0]
        open_faults = db.execute("SELECT count(*) FROM Sensor_Faults WHERE fault_status='open'").fetchone()[0]
    with sync_lock:
        connection = dict(sync_status)
    return {"connection": connection, "counts": counts, "open_faults": open_faults,
            "latest_reading": latest}


@app.get("/api/live")
def live():
    with connect() as db:
        rows = [dict(row) for row in db.execute(
            """SELECT s.sensor_id, s.sensor_name, s.measurement_unit, r.sensor_value,
                      r.recorded_at, r.is_valid, t.train_name, c.coach_number
               FROM Sensors s JOIN Compartments p ON p.compartment_id=s.compartment_id
               JOIN Coaches c ON c.coach_id=p.coach_id JOIN Trains t ON t.train_id=c.train_id
               JOIN Sensor_Readings r ON r.reading_id=(
                   SELECT reading_id FROM Sensor_Readings
                   WHERE sensor_id=s.sensor_id ORDER BY recorded_at DESC, reading_id DESC LIMIT 1
               )
               ORDER BY t.train_name, c.coach_number, s.sensor_name"""
        )]
    return {"records": rows}


@app.get("/api/tables")
def tables():
    result = []
    with connect() as db:
        for group, names in GROUPS.items():
            for name in names:
                columns = table_columns(db, name)
                foreign = foreign_keys(db, name)
                result.append({
                    "name": name, "group": group,
                    "primary_key": next(col["name"] for col in columns if col["pk"]),
                    "columns": [
                        {"name": col["name"], "type": col["type"], "primary_key": bool(col["pk"]),
                         "foreign_key": next(({"table": fk["table"], "column": fk["to"]}
                                              for fk in foreign if fk["from"] == col["name"]), None)}
                        for col in columns
                    ],
                    "count": db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0],
                })
    return {"groups": GROUPS, "tables": result}


@app.get("/api/tables/{table}/rows")
def table_rows(
    table: str, search: str = "", sort: str = "", direction: str = "desc",
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
    row_id: int | None = None,
):
    if table not in TABLES:
        raise HTTPException(404, "Unknown table")
    with connect() as db:
        columns = table_columns(db, table)
        names = [col["name"] for col in columns]
        sort_col = sort if sort in names else TABLES[table]
        conditions, params = [], []
        if search:
            conditions.append("(" + " OR ".join(f'CAST("{col}" AS TEXT) LIKE ?' for col in names) + ")")
            params.extend([f"%{search}%"] * len(names))
        if row_id is not None:
            conditions.append(f'"{TABLES[table]}"=?')
            params.append(row_id)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        total = db.execute(f'SELECT count(*) FROM "{table}"{where}', params).fetchone()[0]
        rows = [dict(row) for row in db.execute(
            f'SELECT * FROM "{table}"{where} ORDER BY "{sort_col}" {("ASC" if direction.lower() == "asc" else "DESC")} LIMIT ? OFFSET ?',
            [*params, page_size, (page - 1) * page_size],
        )]
        foreign = foreign_keys(db, table)
    return {"table": table, "columns": [
        {"name": col["name"], "type": col["type"], "primary_key": bool(col["pk"]),
         "foreign_key": next(({"table": fk["table"], "column": fk["to"]}
                              for fk in foreign if fk["from"] == col["name"]), None)}
        for col in columns
    ], "rows": rows, "total": total, "page": page, "page_size": page_size}


@app.delete("/api/tables/{table}/rows")
@serialized
def delete_rows(table: str, ids: list[int] = Query(...)):
    if table not in TABLES:
        raise HTTPException(404, "Unknown table")
    if not ids or len(ids) > 500:
        raise HTTPException(400, "Select between 1 and 500 rows.")
    pk = TABLES[table]
    deleted_sources = []
    with connect() as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            if table == "Sensor_Readings":
                deleted_sources = [row[0] for row in db.execute(
                    f'SELECT source_record_key FROM "{table}" WHERE "{pk}" IN ({",".join("?" for _ in ids)})',
                    ids,
                ).fetchall()]
            if table == "Events":
                deleted_sources = [row[0] for row in db.execute(
                    f'SELECT source_event_id FROM "{table}" WHERE "{pk}" IN ({",".join("?" for _ in ids)})',
                    ids,
                ).fetchall()]
            if deleted_sources:
                state = read_state()
                state["tombstones"] = list(dict.fromkeys(state["tombstones"] + deleted_sources))
                write_state(state)
            result = db.execute(
                f'DELETE FROM "{table}" WHERE "{pk}" IN ({",".join("?" for _ in ids)})', ids
            )
            db.commit()
        except sqlite3.IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, f"Deletion blocked by a related record: {exc}") from exc
    return {"deleted": result.rowcount, "message": "Local SQLite records deleted; Firebase was not changed."}


@app.get("/api/relationships")
def relationships():
    entities, edges = [], []
    with connect() as db:
        for table, pk in TABLES.items():
            entities.append({"name": table, "primary_key": pk})
            for fk in foreign_keys(db, table):
                edges.append({"from": fk["table"], "to": table, "column": fk["from"]})
    return {"entities": entities, "relationships": edges}


@app.get("/api/analytics")
def analytics(start: str = "", end: str = ""):
    if start and len(start) == 10:
        start += "T00:00:00+00:00"
    if end and len(end) == 10:
        end += "T23:59:59.999999+00:00"
    date_filter = ""
    date_params = []
    if start:
        date_filter += " AND r.recorded_at>=?"
        date_params.append(start)
    if end:
        date_filter += " AND r.recorded_at<=?"
        date_params.append(end)
    with connect() as db:
        temperature = [dict(row) for row in db.execute(
            """SELECT t.train_name, c.coach_number, r.recorded_at, r.sensor_value
               FROM Sensor_Readings r JOIN Sensors s ON s.sensor_id=r.sensor_id
               JOIN Compartments p ON p.compartment_id=s.compartment_id
               JOIN Coaches c ON c.coach_id=p.coach_id JOIN Trains t ON t.train_id=c.train_id
               WHERE s.sensor_type='temperature' AND r.is_valid=1""" + date_filter +
            " ORDER BY r.recorded_at DESC LIMIT 500", date_params)]
        temperature_by_coach = [dict(row) for row in db.execute(
            """SELECT t.train_name, c.coach_number, count(r.reading_id) AS samples,
                      round(avg(r.sensor_value), 2) AS average_c,
                      min(r.sensor_value) AS minimum_c, max(r.sensor_value) AS maximum_c
               FROM Sensor_Readings r JOIN Sensors s ON s.sensor_id=r.sensor_id
               JOIN Compartments p ON p.compartment_id=s.compartment_id
               JOIN Coaches c ON c.coach_id=p.coach_id JOIN Trains t ON t.train_id=c.train_id
               WHERE s.sensor_type='temperature' AND r.is_valid=1""" + date_filter +
            " GROUP BY t.train_name, c.coach_number ORDER BY average_c DESC", date_params)]
        by_severity = [dict(row) for row in db.execute(
            """SELECT severity, count(*) AS total FROM Events
               WHERE (?='' OR event_timestamp>=?) AND (?='' OR event_timestamp<=?)
               GROUP BY severity ORDER BY total DESC""", (start, start, end, end))]
        incidents = [dict(row) for row in db.execute(
            """SELECT t.train_name, c.coach_number, count(i.incident_id) AS total
               FROM Coaches c JOIN Trains t ON t.train_id=c.train_id
               JOIN Compartments p ON p.coach_id=c.coach_id
               LEFT JOIN Incidents i ON i.compartment_id=p.compartment_id
                 AND (?='' OR i.started_at>=?) AND (?='' OR i.started_at<=?)
               GROUP BY t.train_name, c.coach_number ORDER BY total DESC""",
            (start, start, end, end))]
        faults = [dict(row) for row in db.execute(
            """SELECT s.sensor_name, f.fault_type, f.fault_status, f.detected_at
               FROM Sensor_Faults f JOIN Sensors s ON s.sensor_id=f.sensor_id
               WHERE (?='' OR f.detected_at>=?) AND (?='' OR f.detected_at<=?)
               ORDER BY f.detected_at DESC LIMIT 100""", (start, start, end, end))]
        recovery = db.execute(
            """SELECT count(*) AS total,
                      sum(CASE WHEN recovery_status='successful' THEN 1 ELSE 0 END) AS successful
               FROM Recovery_Records WHERE (?='' OR recovery_timestamp>=?)
                 AND (?='' OR recovery_timestamp<=?)""", (start, start, end, end)
        ).fetchone()
        smoke = [dict(row) for row in db.execute(
            """SELECT r.recorded_at, r.sensor_value, s.sensor_name
               FROM Sensor_Readings r JOIN Sensors s ON s.sensor_id=r.sensor_id
               WHERE s.sensor_type='smoke' AND r.is_valid=1""" + date_filter +
            " ORDER BY r.recorded_at DESC LIMIT 200", date_params)]
        transitions = [dict(row) for row in db.execute(
            """SELECT event_type, event_timestamp, severity FROM Events
               WHERE lower(event_type) LIKE '%door%' AND (?='' OR event_timestamp>=?)
                 AND (?='' OR event_timestamp<=?) ORDER BY event_timestamp DESC LIMIT 200""",
            (start, start, end, end))]
        emergency_frequency = [dict(row) for row in db.execute(
            """SELECT t.train_name, c.coach_number, count(e.event_id) AS total
               FROM Events e JOIN Compartments p ON p.compartment_id=e.compartment_id
               JOIN Coaches c ON c.coach_id=p.coach_id JOIN Trains t ON t.train_id=c.train_id
               WHERE (lower(e.event_type) LIKE '%emergency%' OR lower(e.event_type) LIKE '%chain%')
                 AND lower(e.event_type) NOT LIKE '%releas%'
                 AND (?='' OR e.event_timestamp>=?) AND (?='' OR e.event_timestamp<=?)
               GROUP BY t.train_name, c.coach_number ORDER BY total DESC""",
            (start, start, end, end))]
    temperature.reverse()
    smoke.reverse()
    return {
        "temperature": temperature, "temperature_by_coach": temperature_by_coach,
        "smoke": smoke, "event_severity": by_severity,
        "coach_incidents": incidents, "faults": faults,
        "recovery": {"total": recovery["total"] or 0, "successful": recovery["successful"] or 0},
        "door_transitions": transitions, "emergency_frequency": emergency_frequency,
    }


@app.get("/api/settings")
def settings():
    state = read_state()
    with sync_lock:
        connection = dict(sync_status)
    return {"interval_seconds": state["interval_seconds"], "firebase_configured": bool(
        os.getenv("FIREBASE_DATABASE_URL", "").strip()), "connection": connection}


@app.put("/api/settings")
@serialized
def update_settings(payload: dict):
    try:
        interval = int(payload.get("interval_seconds"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "Interval must be a whole number of seconds.") from exc
    if not 1 <= interval <= 3600:
        raise HTTPException(400, "Interval must be between 1 and 3600 seconds.")
    state = read_state()
    state["interval_seconds"] = interval
    write_state(state)
    sync_wake.set()
    return {"interval_seconds": interval}


@app.post("/api/maintenance/delete-range")
@serialized
def delete_range(payload: dict):
    start, end = payload.get("start"), payload.get("end")
    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "Provide valid ISO dates for the deletion range.") from exc
    if start_date > end_date:
        raise HTTPException(400, "Provide a valid start and end date.")
    start_at = datetime.combine(start_date, datetime_time.min, timezone.utc).isoformat()
    end_at = datetime.combine(end_date + timedelta(days=1), datetime_time.min, timezone.utc).isoformat()
    with connect() as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT source_record_key FROM Sensor_Readings WHERE recorded_at>=? AND recorded_at<?",
                (start_at, end_at),
            ).fetchall()
            state = read_state()
            state["tombstones"] = list(dict.fromkeys(state["tombstones"] + [row[0] for row in rows]))
            write_state(state)
            result = db.execute(
                "DELETE FROM Sensor_Readings WHERE recorded_at>=? AND recorded_at<?",
                (start_at, end_at),
            )
            db.commit()
        except sqlite3.IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, f"Deletion blocked by a related record: {exc}") from exc
    return {"deleted": result.rowcount, "message": "Only local sensor readings were affected."}


@app.post("/api/maintenance/clear")
@serialized
def clear_database():
    state = read_state()
    with connect() as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            for table, source_column in (("Sensor_Readings", "source_record_key"), ("Events", "source_event_id")):
                rows = db.execute(f'SELECT "{source_column}" FROM "{table}" WHERE "{source_column}" IS NOT NULL').fetchall()
                state["tombstones"] = list(dict.fromkeys(state["tombstones"] + [row[0] for row in rows]))
            write_state(state)
            counts = {table: db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] for table in TABLES}
            for table in ("Recovery_Records", "Sensor_Faults", "Alerts", "Events", "Sensor_Readings",
                          "Incidents", "Sensors", "Compartments", "Coaches", "Trains"):
                db.execute(f'DELETE FROM "{table}"')
            db.commit()
        except sqlite3.IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, f"Could not clear local database: {exc}") from exc
    return {"deleted": counts, "message": "Local SQLite cleared; Firebase data was not changed or re-imported."}


@app.post("/api/maintenance/backup")
@serialized
def backup_database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    output = io.BytesIO()
    with tempfile.TemporaryDirectory() as directory:
        snapshot = Path(directory) / "railway.sqlite"
        with closing(connect()) as source, closing(sqlite3.connect(snapshot)) as destination:
            source.backup(destination)
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, "railway.sqlite")
            archive.writestr("railway.state.json", json.dumps(read_state(), indent=2))
    output.seek(0)
    return StreamingResponse(output, media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="railway-backup.zip"'
    })


@app.get("/api/export/{table}")
def export_table(table: str):
    if table not in TABLES:
        raise HTTPException(404, "Unknown table")
    with connect() as db:
        rows = db.execute(f'SELECT * FROM "{table}" ORDER BY "{TABLES[table]}"').fetchall()
        columns = [item["name"] for item in table_columns(db, table)]
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(columns)
    writer.writerows([tuple(row) for row in rows])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})


if (ROOT / "dist").exists():
    app.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="dashboard")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.app:app", host="127.0.0.1", port=8000, reload=False)
