# Rail Observatory

A local railway monitoring dashboard built with React, Tailwind CSS, FastAPI and SQLite. The database starts empty: operational records are created only from received Firebase data or from explicit sensor validation and state-transition rules. Firebase access is read-only.

## Run locally

1. Install Python 3.10+ and Node.js 18+.
2. In this directory, install the dependencies:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python -m pip install -r requirements.txt
   npm install
   npm run build
   ```

3. Copy `.env.example` to `.env`. To enable ingestion, set `FIREBASE_DATABASE_URL` to the HTTPS root of your Firebase Realtime Database. Leave it empty to run offline.
4. Start the dashboard:

   ```powershell
   .\.venv\Scripts\python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
   ```

   Open `http://127.0.0.1:8000`. For frontend development, run `npm run dev` in a second terminal.

## Firebase source shape

The read-only polling adapter consumes the existing paths `trains/{train}/live_data/{coach}` and `trains/{train}/events/{event}`. Live sensor aliases include `temperature`, `smoke_value`/`mq2`, `chain_pulled`, `door_status`, and `distance_cm`. Event documents may include `type`, `severity`, `timestamp`, `coach`, and a description. Confirm these names against your actual Firebase documents before deployment. An unknown document shape does not create guessed sensor values.

The configured interval samples the latest observed numeric live values. Range checks use the sensor's configured validation bounds. Temperature threshold transitions use the stored threshold; door and emergency events are created only when an observed state changes. Incidents are grouped from recorded high-severity/emergency events, alerts are associated with qualifying events, and recovery records are created only after an invalid measurement is followed by a valid one. Recovery never modifies or fabricates a measurement. All source IDs are unique.

The local SQLite file is `data/railway.sqlite` by default. `RAIL_DB` can point to another path. A neighboring JSON state file holds source-key tombstones and the selected sampling interval; it is included in backups. Tombstones prevent deleted event documents and historical sampling slots from being re-imported. New future samples remain eligible for collection after a local clear.

## Data model

Exactly ten application tables are created: `Trains`, `Coaches`, `Compartments`, `Sensors`, `Sensor_Readings`, `Events`, `Alerts`, `Incidents`, `Sensor_Faults`, and `Recovery_Records`. Foreign-key enforcement is enabled on every database connection. Indexed time-series and relationship columns support the dashboard queries. Parent deletion is restricted while dependent records exist.

The database explorer supports schema/type metadata, primary/foreign-key badges, filtering, sorting, pagination, CSV export and confirmed local-only deletion. The ER view is read from SQLite's foreign-key catalog. Analytics are generated from SQL joins and actual stored readings/events. Backups use SQLite's online backup API.

## Tests and build

```powershell
python -m unittest discover -s tests -v
npm run build
```
