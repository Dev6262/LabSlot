from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
import sqlite3

from fastapi.testclient import TestClient

from app import create_app, session


class LabSlotTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "test.sqlite3"
        self.client = self.enterContext(TestClient(create_app(self.db)))
        self.slot = self.client.get("/api/slots").json()[0]["id"]

    def book(self, student="asha", slot=None):
        return self.client.post("/api/bookings", json={"student": student, "slot_id": slot or self.slot})

    def cancel(self, booking, student="asha"):
        return self.client.post(f"/api/bookings/{booking}/cancel", json={"student": student})

    def current(self, student="asha"):
        return next(s for s in self.client.get("/api/slots", params={"student": student}).json() if s["id"] == self.slot)

    def test_home_and_seeded_schedule(self):
        self.assertIn("Booking schedule", self.client.get("/").text)
        self.assertIn("text/css", self.client.get("/styles.css").headers["content-type"])
        slots = self.client.get("/api/slots").json()
        self.assertEqual(len(slots), 84)
        self.assertEqual(len({(s["workstation"], s["starts_at"]) for s in slots}), 84)
        self.assertEqual(self.current()["is_booked"], 0)

    def test_booking_is_visible_to_the_student(self):
        result = self.book()
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json()["status"], "confirmed")
        self.assertEqual(self.current()["my_status"], "confirmed")
        self.assertEqual(self.current("kabir")["is_booked"], 1)
        self.assertIsNone(self.current("kabir")["my_status"])

    def test_fifo_cancellation_promotes_exactly_one_student(self):
        asha = self.book().json()
        kabir = self.book("kabir").json()
        self.book("meera")
        self.assertEqual(kabir["status"], "waiting")
        self.assertEqual(self.current("meera")["queue_position"], 2)
        self.assertTrue(self.cancel(asha["id"]).json()["promoted"])
        self.assertEqual(self.current("kabir")["my_status"], "confirmed")
        self.assertEqual(self.current("meera")["queue_position"], 1)
        self.assertFalse(self.cancel(asha["id"]).json()["promoted"])
        self.assertTrue(self.cancel(kabir["id"], "kabir").json()["promoted"])
        self.assertEqual(self.current("meera")["my_status"], "confirmed")

    def test_waitlist_withdrawal_keeps_current_booking(self):
        self.book()
        kabir = self.book("kabir").json()
        self.book("meera")
        self.assertFalse(self.cancel(kabir["id"], "kabir").json()["promoted"])
        self.assertEqual(self.current()["my_status"], "confirmed")
        self.assertEqual(self.current("meera")["queue_position"], 1)

    def test_repeat_submission_returns_same_entry(self):
        first = self.book()
        retry = self.book()
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(first.json(), retry.json())

    def test_validation_unknown_slot_and_wrong_profile(self):
        first = self.book().json()
        self.assertEqual(self.cancel(first["id"], "kabir").status_code, 404)
        self.assertEqual(self.book(slot=999999).status_code, 404)
        self.assertEqual(self.book("not-a-demo-student").status_code, 422)
        self.assertEqual(self.current()["my_status"], "confirmed")

    def test_past_slot_cannot_be_booked(self):
        with session(self.db, write=True) as db:
            slot = db.execute("INSERT INTO slots(workstation, starts_at) VALUES ('WS-01','2000-01-01T10:00:00')").lastrowid
        self.assertEqual(self.book(slot=slot).status_code, 409)

    def test_simultaneous_requests_confirm_exactly_one(self):
        gate = Barrier(2, timeout=5)
        def race(student):
            gate.wait()
            result = self.book(student)
            return result.status_code, result.json()["status"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(race, ["asha", "kabir"]))
        self.assertCountEqual(results, [(201, "confirmed"), (201, "waiting")])
        self.assertEqual(self.current()["waiting"], 1)

    def test_database_rejects_second_confirmed_entry(self):
        self.book()
        with self.assertRaises(sqlite3.IntegrityError):
            with session(self.db, write=True) as db:
                db.execute("INSERT INTO entries(slot_id,student,status) VALUES (?, 'kabir', 'confirmed')", (self.slot,))
        self.assertEqual(self.current()["my_status"], "confirmed")
