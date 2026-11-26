import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from backend import app as application


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.previous_db = application.DB_PATH
        self.previous_state = application.STATE_PATH
        application.DB_PATH = Path(self.directory.name) / "railway.sqlite"
        application.STATE_PATH = Path(self.directory.name) / "railway.state.json"
        application.init_db()

    def tearDown(self):
        application.DB_PATH = self.previous_db
        application.STATE_PATH = self.previous_state
        self.directory.cleanup()

    def test_database_has_exactly_ten_empty_application_tables(self):
        with application.connect() as db:
            names = {
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            self.assertEqual(names, set(application.TABLES))
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertTrue(all(
                db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] == 0
                for table in application.TABLES
            ))

    def test_relationships_are_enforced_and_parent_deletion_is_restricted(self):
        with application.connect() as db:
            db.execute("INSERT INTO Trains(train_number, train_name) VALUES('T1','Train 1')")
            train_id = db.execute("SELECT train_id FROM Trains").fetchone()[0]
            db.execute("INSERT INTO Coaches(train_id, coach_number) VALUES(?, 'C1')", (train_id,))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM Trains WHERE train_id=?", (train_id,))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO Coaches(train_id, coach_number) VALUES(999,'C2')")

    def test_firebase_sample_import_creates_only_observed_sensor_records(self):
        application.process_firebase_tree({
            "trains": {
                "T1": {
                    "live_data": {"C1": {"temperature": 22.5}},
                    "events": {},
                }
            }
        })
        with application.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM Sensor_Readings").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT sensor_value FROM Sensor_Readings").fetchone()[0], 22.5)
            self.assertEqual(db.execute("SELECT count(*) FROM Events").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM Sensor_Faults").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM Recovery_Records").fetchone()[0], 0)

    def test_deleted_firebase_event_is_not_reimported(self):
        tree = {"trains": {"T1": {
            "live_data": {"C1": {}},
            "events": {"event-1": {"type": "Door closed", "severity": "INFO", "coach": "C1"}},
        }}}
        application.process_firebase_tree(tree)
        with application.connect() as db:
            event_id = db.execute("SELECT event_id FROM Events").fetchone()[0]
        application.delete_rows("Events", [event_id])
        application.process_firebase_tree(tree)
        with application.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM Events").fetchone()[0], 0)

    def test_fault_recovery_requires_a_later_valid_measurement(self):
        source = {"trains": {"T1": {"live_data": {"C1": {"temperature": -127}}}}}
        with patch.object(application.time, "time", return_value=1000):
            application.process_firebase_tree(source)
        with application.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM Sensor_Faults").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM Recovery_Records").fetchone()[0], 0)
        source["trains"]["T1"]["live_data"]["C1"]["temperature"] = 25
        with patch.object(application.time, "time", return_value=1005):
            application.process_firebase_tree(source)
        with application.connect() as db:
            fault = db.execute("SELECT fault_status FROM Sensor_Faults").fetchone()[0]
            recovery = db.execute("SELECT recovery_status, recovered_value FROM Recovery_Records").fetchone()
            self.assertEqual(fault, "resolved")
            self.assertEqual(tuple(recovery), ("successful", 25))


if __name__ == "__main__":
    unittest.main()
