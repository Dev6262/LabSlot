# LabSlot

LabSlot is a campus workstation booking demo. Students can reserve fixed 30-minute slots, join a full slot's waitlist, and see the first person in line automatically take over when the reservation is cancelled.

![LabSlot booking schedule](docs/labslot.png)

## Run locally

Prerequisite: Python 3.12. No external API, database server, or credentials are required.

From the project folder:

```sh
python -m venv .venv
```

Activate it in Windows PowerShell with `.\.venv\Scripts\Activate.ps1`, or on macOS/Linux with `source .venv/bin/activate`. On Windows, if PowerShell blocks activation, replace `python` in the next commands with `.\.venv\Scripts\python.exe`.

```sh
python -m pip install -r requirements.txt
python -m uvicorn app:app
```

Open [the booking page](http://127.0.0.1:8000) or [the API docs](http://127.0.0.1:8000/docs). The app creates a local SQLite database under `data/` and seeds three workstations and four slots per workstation for each of the next seven days. Times use the computer running LabSlot.

## Try the demo

1. As **Asha**, book any open slot.
2. Switch to **Kabir**, join the waitlist for the same slot, and note position 1.
3. Switch to **Meera** and join the same waitlist at position 2.
4. Switch back to **Asha** and cancel. Kabir is confirmed; Meera moves to position 1.
5. To demo simultaneous booking, load an open slot as two different students in two tabs. Submit both without refreshing. One is confirmed, the other is waitlisted.

## How the backend works

| Endpoint | What it does |
| --- | --- |
| `GET /api/slots?student=asha` | Lists future slots, availability, and the student's booking or queue position |
| `POST /api/bookings` | Confirms an open slot or joins the waitlist; a repeat submission returns the current entry |
| `POST /api/bookings/{id}/cancel` | Cancels a reservation or leaves the waitlist; if the reservation was confirmed, promotes the oldest waiting entry |

FastAPI serves the API and a plain JavaScript interface. SQLite stores slots and booking entries, including cancelled entries. Booking and cancellation use `BEGIN IMMEDIATE` so the read and write cannot race another writer. A **partial unique index** on the slot ID for confirmed entries enforces one reservation per slot. Another index prevents one student from holding multiple active entries for the same slot. Cancellation and first-in, first-out promotion commit together.

## Tests

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

Tests cover simultaneous requests, the database constraint, promotion order, waitlist withdrawal, repeated requests, invalid profiles, preventing bookings for past slots, and the served UI entry point. GitHub Actions is configured to run the test suite on pushes and pull requests.

## Scope

LabSlot is a local demo with fictional student profiles, not a production reservation system. The profile picker is not authentication. Do not expose this demo to the public internet as a working service. Production would require sign-in, authorization, an admin schedule, and explicit time-zone handling.

## Explain it in an interview

Start with the race: two students can both see an open slot before either request reaches the server. The availability badge is only a snapshot. The server decides inside a database transaction, and the unique index is a final backstop. A cancellation and promotion use the same transaction, so another request cannot take the opening between those two actions.
