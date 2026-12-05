from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
import os
import sqlite3

from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS slots (
    id INTEGER PRIMARY KEY,
    workstation TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    UNIQUE (workstation, starts_at)
);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_id INTEGER NOT NULL REFERENCES slots(id),
    student TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('confirmed', 'waiting', 'cancelled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_confirmation_per_slot
ON entries(slot_id) WHERE status = 'confirmed';
CREATE UNIQUE INDEX IF NOT EXISTS one_active_entry_per_student_slot
ON entries(slot_id, student) WHERE status IN ('confirmed', 'waiting');
CREATE INDEX IF NOT EXISTS slot_waitlist ON entries(slot_id, id)
WHERE status = 'waiting';
"""

def connect(path):
    db = sqlite3.connect(path, timeout=8, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db

@contextmanager
def session(path, write=False):
    db = connect(path)
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        if write:
            db.commit()
    except BaseException:
        if write:
            db.rollback()
        raise
    finally:
        db.close()

def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with session(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
    with session(path, write=True) as db:
        rows = [
            (station, f"{date.today()+timedelta(days=day)}T{time}:00")
            for day in range(1, 8)
            for station in ("WS-01", "WS-02", "WS-03")
            for time in ("10:00", "10:30", "11:00", "11:30")
        ]
        db.executemany("INSERT OR IGNORE INTO slots(workstation, starts_at) VALUES (?, ?)", rows)

Student = Literal["asha", "kabir", "meera"]

class RequestBooking(BaseModel):
    slot_id: Annotated[int, Field(gt=0)]
    student: Student

class CancelBooking(BaseModel):
    student: Student

def create_app(path=None):
    database = Path(path or os.getenv("LABSLOT_DB", "data/labslot.sqlite3"))

    @asynccontextmanager
    async def lifespan(_):
        initialize(database)
        yield

    api = FastAPI(title="LabSlot", version="1.0.0", lifespan=lifespan)

    @api.get("/api/slots")
    def list_slots(student: Student = "asha"):
        with session(database) as db:
            rows = db.execute("""
                SELECT s.id, s.workstation, s.starts_at, mine.id AS entry_id,
                    mine.status AS my_status,
                    EXISTS(SELECT 1 FROM entries a
                           WHERE a.slot_id = s.id AND a.status = 'confirmed') AS is_booked,
                    (SELECT COUNT(*) FROM entries w
                         WHERE w.slot_id = s.id AND w.status = 'waiting') AS waiting,
                    CASE WHEN mine.status = 'waiting' THEN
                        (SELECT COUNT(*) FROM entries q WHERE q.slot_id = s.id
                           AND q.status = 'waiting' AND q.id <= mine.id)
                    END AS queue_position
                FROM slots s LEFT JOIN entries mine
                    ON mine.slot_id = s.id AND mine.student = ?
                       AND mine.status IN ('confirmed', 'waiting')
                WHERE s.starts_at >= ?
                ORDER BY s.starts_at, s.workstation
            """, (student, datetime.now().isoformat(timespec="seconds"))).fetchall()
        return [dict(r) for r in rows]

    @api.post("/api/bookings", status_code=201)
    def book(body: RequestBooking, response: Response):
        with session(database, write=True) as db:
            slot = db.execute("SELECT starts_at FROM slots WHERE id=?", (body.slot_id,)).fetchone()
            if not slot:
                raise HTTPException(404, "Slot not found.")
            if datetime.fromisoformat(slot["starts_at"]) <= datetime.now():
                raise HTTPException(409, "This slot has already started.")
            current = db.execute(
                "SELECT id, status FROM entries WHERE slot_id=? AND student=? "
                "AND status IN ('confirmed', 'waiting')", (body.slot_id, body.student)
            ).fetchone()
            if current:
                response.status_code = 200
                return dict(current)
            taken = db.execute(
                "SELECT 1 FROM entries WHERE slot_id=? AND status='confirmed'", (body.slot_id,)
            ).fetchone()
            status = "waiting" if taken else "confirmed"
            result = db.execute("INSERT INTO entries(slot_id, student, status) VALUES (?, ?, ?)",
                                (body.slot_id, body.student, status))
            return {"id": result.lastrowid, "status": status}

    @api.post("/api/bookings/{booking_id}/cancel")
    def cancel(booking_id: int, body: CancelBooking):
        with session(database, write=True) as db:
            entry = db.execute(
                "SELECT * FROM entries WHERE id=? AND student=?", (booking_id, body.student)
            ).fetchone()
            if not entry:
                raise HTTPException(404, "Booking not found.")
            if entry["status"] == "cancelled":
                return {"status": "cancelled", "promoted": False}
            db.execute("UPDATE entries SET status='cancelled' WHERE id=?", (booking_id,))
            promoted = False
            if entry["status"] == "confirmed":
                next_up = db.execute(
                    "SELECT id FROM entries WHERE slot_id=? AND status='waiting' ORDER BY id LIMIT 1",
                    (entry["slot_id"],)
                ).fetchone()
                if next_up:
                    db.execute("UPDATE entries SET status='confirmed' WHERE id=?", (next_up["id"],))
                    promoted = True
            return {"status": "cancelled", "promoted": promoted}

    api.mount("/", StaticFiles(directory=Path(__file__).with_name("static"), html=True), name="ui")
    return api

app = create_app()

