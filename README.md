# Social Service Appointment Access Analysis

Cleans messy appointment, attendance and capacity records, stores them in SQLite, calculates access measures (waiting interval, no-show and cancellation rate, capacity utilisation) and presents them in an interactive dashboard with drill-down to supporting records. Full write-up: [`docs/REPORT.md`](docs/REPORT.md).

## Quick start
Requires Python 3.9+. The analysis pipeline and the static dashboard use only the standard library. The live app (adding appointments) needs Flask, and the tests need pytest: `pip install -r requirements.txt`.

```bash
python3 run.py all                 # generate data -> clean -> SQLite -> dashboard (read-only copy)
python3 run.py serve               # live app at http://127.0.0.1:8000 with the Add appointment form
python3 -m pytest                  # run the 55 tests
```

| Command | Purpose |
|---|---|
| `python3 run.py generate` | Create seeded synthetic CSVs in `data/` |
| `python3 run.py build` | Clean, store, compute measures, render the dashboard |
| `python3 run.py query "SELECT ..."` | Read-only SQL against `output/access.db` |
| `python3 run.py serve [port]` | Live app: dashboard plus the add-appointment form (needs Flask) |

## Adding appointments
Start the live app (`python3 run.py serve`), open http://127.0.0.1:8000 and use **Add an appointment**: choose the service, enter a client reference and the request and appointment dates, then leave the outcome as *Scheduled* or enter it if the appointment has already happened. Later, select the booking in **Inspect supporting records** and use **Record outcome** (Attended / No-show / Cancelled).

Each change is validated (listed service, valid dates, appointment not before request, client reference format), appended to `data/requests.csv` / `data/attendance.csv`, and the database and every figure are rebuilt. A *Scheduled* booking holds a capacity slot but is not counted in no-show or cancellation rates until its outcome is recorded. If the appointment falls in a week with no capacity record, the app warns you and leaves it out of utilisation. The same operations are available as an API: `POST /api/appointments`, `POST /api/appointments/<id>/outcome`, `GET /api/summary`.

Because additions are written to the CSV files, re-running `python3 run.py generate` regenerates the sample data and discards them. Back up `data/` first if you want to keep your entries.

To analyse your own data, replace the three files in `data/` (same columns) and run `python3 run.py build`.

## Project structure
```
appointment-access-analysis/
├── run.py                     command-line entry point
├── src/access/
│   ├── config.py              paths, service aliases, buckets, thresholds
│   ├── generate.py            seeded synthetic data with injected problems
│   ├── cleaning.py            label/date normalisation, de-duplication, merging, data-issue log
│   ├── metrics.py             waits, rates, utilisation, confidence intervals, findings text
│   ├── ingest.py              validated add-appointment / record-outcome (appends to the CSVs)
│   ├── webapp.py              Flask live app and JSON API
│   ├── store.py               SQLite schema, loading, read-only query helper
│   ├── dashboard.py           renders the HTML dashboard (static or live mode)
│   └── templates/dashboard.html
├── tests/                     55 pytest tests (cleaning, metrics, ingest, web API)
├── data/                      input CSVs
├── output/                    access.db and dashboard.html (generated)
└── docs/REPORT.md             project report
```

## Database
`output/access.db` contains `raw_requests`, `raw_attendance`, `capacity`, `appointments` (one clean row per booking, with a `flags` column), `data_issues` and the view `service_summary`. Example:

```sql
SELECT service, bookings, mean_wait_days, noshow_pct, cancel_pct
FROM service_summary ORDER BY mean_wait_days DESC;
```

## Measures
- **Waiting interval**: appointment date − request date (mean, median, 90th percentile, buckets).
- **No-show / cancellation rate**: count ÷ bookings with a known outcome, with 95% Wilson confidence intervals.
- **Capacity utilisation**: slots held (not cancelled) ÷ slots available over weeks with a capacity record; effective utilisation counts attended slots only.

## Notes
The data is synthetic and seeded (`seed=7`), so results are reproducible; they demonstrate the method and do not describe a real organisation.


## Run the live interactive dashboard

From the project root, install dependencies and start the Flask application:

```bash
/opt/anaconda3/bin/python3.14 -m pip install -r requirements.txt
/opt/anaconda3/bin/python3.14 run.py serve 8501
```

Open `http://127.0.0.1:8501` in Chrome. Keep the terminal running while using the app. The dashboard is interactive: use the navigation buttons to open one section at a time, add appointments, update outcomes, filter booking records and export CSV. Changes are saved and analytics are recalculated. To stop the server, press `Ctrl+C` in the terminal.


### Interactive chart behaviour

Charts animate into view when their navigation section is opened. Hover over service bars, waiting-time columns, stacked distribution segments, and weekly trend points to see the corresponding values and supporting details. The charts respect the operating system's reduced-motion accessibility preference.


### Hover information

A floating tooltip card appears beside the pointer when hovering chart bars and distribution segments. Move the pointer directly over a colored bar or column to reveal its details.


## UI refresh

The frontend now uses a clean, light Nexus-inspired layout: a fixed left sidebar, top search/action bar, KPI cards, a dashboard overview panel, and separate navigation pages for findings, service analysis, waiting analysis, capacity, data quality, appointment entry, and booking records. The underlying Flask routes, data calculations, and SQLite storage remain in place.


### Chart rendering fix

The Nexus-style header now retains hidden compatibility fields used by the dashboard's existing JavaScript initialization. This allows the metric bars, service comparison table, waiting distribution, and other charts to render inside their selected navigation sections.


## Responsive layout update

The dashboard layout has been normalized for desktop, tablet and mobile widths. The sidebar collapses to an icon rail on smaller screens, the top search/actions wrap cleanly, KPI cards reflow, waiting charts switch from two columns to one, chart SVGs scale to their containers, and wide tables scroll horizontally rather than breaking the page.


## Full-page layout

The main content now expands across the available browser width instead of being constrained to a narrow centered column. KPI cards and dashboard panels use the available horizontal space, while tablet and mobile breakpoints preserve responsive stacking and avoid horizontal page overflow.


## Page and interaction animations

Every navigation page now plays a smooth entrance animation when opened, including when revisited. Dashboard cards and KPI tiles appear with a staggered reveal. Sidebar selection, buttons, cards and the overview illustration have subtle hover/press motion. Chart animations replay whenever their page is reopened. Animations respect the user's reduced-motion accessibility preference.


## Login and accounts

The live dashboard now requires sign-in. On first launch, open the app and choose **Create an account** to register a username and password (minimum 8 characters). Passwords are stored as salted password hashes in `output/users.sqlite3`; the dashboard data database is kept separate. Use **Sign out** in the dashboard to end your session. Keep the `output/.session_secret` file private and do not commit it to a public repository.


## Access

The local dashboard opens directly without a login or registration page. The profile area is shown as a local Guest workspace. API routes are available to the local application without account authentication.


## DEVL learning integration (backend only — UI unchanged)

- **Pandas:** reads source CSV files, profiles missing values and duplicate rows, and builds typed appointment DataFrames.
- **NumPy:** calculates mean, median and standard deviation for waiting days.
- **Data cleaning:** uses the existing cleaning pipeline to standardise labels, parse dates, resolve duplicate booking IDs, merge attendance/capacity and record quality flags.
- **Matplotlib:** creates report PNGs in `output/charts/` without changing the dashboard template or its appearance.
- **REST API:** `/api/pandas-summary` provides Pandas/NumPy statistics; `/api/data-profile` provides source CSV quality profiles; existing `/api/summary` remains unchanged.
- **SQL / SQLite:** existing SQLite database and query functionality are preserved.
- **PostgreSQL:** optional `python3 run.py postgres-load` ETL command.

Install and run:

```bash
pip install -r requirements.txt
python3 run.py serve 8501
```

Optional PostgreSQL support:

```bash
pip install psycopg2-binary
export ACCESSNEXUS_PG_HOST=localhost
export ACCESSNEXUS_PG_PORT=5432
export ACCESSNEXUS_PG_DB=accessnexus
export ACCESSNEXUS_PG_USER=postgres
export ACCESSNEXUS_PG_PASSWORD='your_password'
python3 run.py postgres-load
```

The default application database remains SQLite. PostgreSQL is an optional learning/ETL integration.

## Run AccessNexus with Streamlit

Install dependencies and launch the Streamlit dashboard:

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

The Streamlit adaptation keeps the existing cleaning, metrics, Pandas/NumPy analytics, CSV inputs, and SQLite rebuild pipeline. It provides dashboard, service analysis, appointment records, data quality, add appointment, and outcome update pages.

### Deploy on Streamlit Community Cloud

1. Push this project folder to a GitHub repository.
2. Open https://share.streamlit.io/ and sign in with GitHub.
3. Select **Create app**, choose the repository and branch, and set the main file path to `streamlit_app.py`.
4. Deploy. Community Cloud installs dependencies from `requirements.txt`.

### Demo database persistence note

The application uses SQLite at `output/access.db` and its CSV files as the source of truth. Streamlit Community Cloud runs the app in a managed environment; local files are suitable for a demo but should not be treated as durable shared storage. App restarts, rebuilds, or redeployments can reset changes made to local files. The bundled synthetic dataset is included for demonstration.


## MongoDB Atlas storage (Streamlit deployment)

AccessNexus uses **MongoDB Atlas** as its persistent cloud database. The app reads the original source collections from MongoDB, runs the existing cleaning/metrics pipeline, and writes new appointments and outcomes back to MongoDB. The SQLite file is retained as the one-time migration source and is not used as the live cloud database.

### MongoDB collections

- `raw_requests`: original appointment request rows (including repeated booking IDs where the source data contains revisions)
- `raw_attendance`: attendance/outcome rows
- `capacity`: weekly service capacity
- `appointments`: cleaned appointment records migrated from SQLite
- `data_issues`: data-quality issue summary

### 1. Create a MongoDB Atlas cluster

1. Open https://www.mongodb.com/atlas and sign in or create an account.
2. Create a free shared cluster.
3. Create a **Database User** with a username and password. Save these credentials securely.
4. Under **Network Access**, add `0.0.0.0/0` for this Streamlit Community Cloud demo (Atlas accepts connections from any IP; protect access with a strong database-user password and least-privilege database permissions).
5. Open the cluster's **Connect → Drivers → Python** panel and copy the `mongodb+srv://...` connection string. Replace its password placeholder with the database user's password. URL-encode reserved characters in the password.

### 2. Migrate SQLite data into MongoDB

Install dependencies locally:

```bash
python3 -m pip install -r requirements.txt
```

Set the connection URI in your Mac terminal (replace the example with your real URI):

```bash
export MONGODB_URI='mongodb+srv://USERNAME:PASSWORD@YOUR-CLUSTER.mongodb.net/?retryWrites=true&w=majority'
export MONGODB_DATABASE='accessnexus'
python3 migrate_sqlite_to_mongo.py --replace
```

The migration script reads `output/access.db` and imports all five tables into MongoDB collections. Expected initial counts from the bundled database:

- `raw_requests`: 1,517
- `raw_attendance`: 1,335
- `capacity`: 278
- `appointments`: 1,400
- `data_issues`: 9

The `--replace` flag clears and reloads these target collections. Use it only for the initial migration or when intentionally re-importing the SQLite snapshot.

### 3. Configure Streamlit locally

Create `.streamlit/secrets.toml` (copy `.streamlit/secrets.toml.example`) and enter your Atlas URI:

```toml
[mongo]
uri = "mongodb+srv://USERNAME:PASSWORD@YOUR-CLUSTER.mongodb.net/?retryWrites=true&w=majority"
database = "accessnexus"
```

Then run:

```bash
streamlit run streamlit_app.py
```

Do not commit `.streamlit/secrets.toml` to GitHub. It is ignored by `.gitignore`.

### 4. Deploy to Streamlit Community Cloud

1. Push the project to GitHub without `.streamlit/secrets.toml`.
2. Create an app at https://share.streamlit.io/.
3. Select your repository and set the main file to `streamlit_app.py`.
4. Open the app's **Settings → Secrets** and paste the same TOML content shown above.
5. Save and reboot the app if it is already deployed.

The app uses `st.secrets` to read credentials. The Atlas URI is never hard-coded in Python source.

### Notes

- The dataset is synthetic and intended for a college demonstration.
- The app's live source of truth is MongoDB Atlas; Streamlit local disk is not used to persist new records.
- Analytics are calculated with the existing cleaning, Pandas and NumPy pipeline from source documents fetched from MongoDB.
- MongoDB Atlas Network Access `0.0.0.0/0` is convenient for a Streamlit Cloud demo but broad. Use a strong database password and restrict the database user's permissions to the `accessnexus` database.

---

## Production deployment: original AccessNexus dashboard (Flask + MongoDB Atlas)

**Use this deployment path to publish the original custom HTML dashboard. Do not select `streamlit_app.py` as the hosting entry point.** The Streamlit file is an optional prototype interface and has a different layout. The original dashboard is `src/access/templates/dashboard.html` and is served by the Flask application.

### Deploy on Render

1. Push this project to GitHub. Keep `.streamlit/secrets.toml` and `.env` out of GitHub.
2. In Render, choose **New → Web Service** and connect the `AccessNexus` GitHub repository.
3. Use the repository root as the Root Directory.
4. Set Build Command to `pip install -r requirements.txt`.
5. Set Start Command to `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120`.
6. Add environment variables:
   - `MONGODB_URI`: your MongoDB Atlas connection string
   - `MONGODB_DATABASE`: `accessnexus`
7. Deploy. The health check endpoint is `/health`.

The Flask application serves the existing HTML template without redesigning it. MongoDB Atlas is the persistent source of truth. The existing CSV cleaning, metrics and analytics pipeline is run against temporary CSV exports of the Atlas source collections. New appointments and outcomes are written to Atlas, then the dashboard data is recalculated.

The app requires the Atlas database user to have read/write access to the `accessnexus` database. Configure Atlas Network Access to permit connections from the hosting provider. Avoid exposing credentials in source code, screenshots, README files, or Git commits. If a credential has been exposed, rotate it in Atlas before deploying.

### Important entry-point distinction

- Original custom dashboard: `app.py` → `src/access/webapp.py` → `src/access/templates/dashboard.html` (deploy this with Render).
- Streamlit prototype: `streamlit_app.py` (do not use this entry point when the original UI is required).
