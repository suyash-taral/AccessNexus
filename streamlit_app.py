from __future__ import annotations

import csv
import os
import sys
import tempfile
import threading
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from access import analytics, cleaning, config, ingest, metrics, mongo_store  # noqa: E402

st.set_page_config(
    page_title="AccessNexus Analytics",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.5rem; padding-bottom: 2rem; max-width: 1450px;}
      [data-testid="stMetric"] {background: rgba(128,128,128,.07); padding: 14px 16px; border-radius: 12px; border: 1px solid rgba(128,128,128,.18);}
      .an-subtitle {color: #8b929c; margin-top: -10px; margin-bottom: 18px;}
      div[data-testid="stForm"] {border: 1px solid rgba(128,128,128,.22); border-radius: 12px; padding: 16px;}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("📊 AccessNexus Analytics")
st.markdown('<p class="an-subtitle">Smarter Insights. Better Service Access.</p>', unsafe_allow_html=True)
st.caption("Social Service Appointment Access Analysis · Synthetic demonstration dataset")

_lock = threading.Lock()


@st.cache_resource
def connect_mongodb(uri: str, database_name: str):
    return mongo_store.get_database(uri, database_name)


def mongo_settings():
    try:
        uri = st.secrets["mongo"]["uri"]
        database_name = st.secrets["mongo"].get("database", "accessnexus")
    except Exception:
        uri = os.getenv("MONGODB_URI", "")
        database_name = os.getenv("MONGODB_DATABASE", "accessnexus")
    return uri, database_name


uri, database_name = mongo_settings()
if not uri:
    st.error("MongoDB connection is not configured.")
    st.info('Add your MongoDB Atlas URI in Streamlit Secrets under [mongo] uri = "mongodb+srv://...". See README for setup.')
    st.stop()

try:
    mongo_client, db = connect_mongodb(uri, database_name)
    counts = mongo_store.collection_counts(db)
except Exception as exc:
    st.error(f"Could not connect to MongoDB Atlas: {exc}")
    st.info("Check the Atlas database user, connection string, and Network Access IP allowlist.")
    st.stop()

if counts["raw_requests"] == 0 or counts["raw_attendance"] == 0 or counts["capacity"] == 0:
    st.error("AccessNexus data has not been migrated to MongoDB yet.")
    st.markdown("Run `python migrate_sqlite_to_mongo.py --replace` from the project folder after setting `MONGODB_URI`.")
    st.write("Current collection counts:", counts)
    st.stop()


def build_from_mongodb():
    # The existing cleaning pipeline consumes CSV paths. Export MongoDB's source
    # collections to a temporary folder, run the same cleaning logic, then remove it.
    with tempfile.TemporaryDirectory(prefix="accessnexus-mongo-") as temp_path:
        temp_dir = Path(temp_path)
        mongo_store.export_sources_to_csv(db, temp_dir)
        result = cleaning.clean(
            temp_dir / "requests.csv",
            temp_dir / "attendance.csv",
            temp_dir / "capacity.csv",
        )
        calculated = metrics.compute(result.records, result.capacity)
        notes = metrics.interpret(calculated, result.issues)
        profile = analytics.profile_sources(temp_dir)
    return result, calculated, notes, profile


try:
    result, m, findings, profile = build_from_mongodb()
except Exception as exc:
    st.error(f"Could not load AccessNexus data from MongoDB: {exc}")
    st.stop()

st.sidebar.title("AccessNexus")
st.sidebar.caption("Service access dashboard")
page = st.sidebar.radio(
    "Navigation",
    ["Live Dashboard", "Service Analysis", "Appointment Records", "Data Quality", "Add Appointment"],
    label_visibility="collapsed",
)
st.sidebar.divider()
st.sidebar.metric("Unique bookings", f"{result.raw_counts['unique_bookings']:,}")
st.sidebar.caption(f"Database: MongoDB Atlas · {database_name}")
st.sidebar.caption("Demo data is synthetic.")


def fmt_pct(value):
    return "—" if value is None else f"{value:.1f}%"


def fmt_days(value):
    return "—" if value is None else f"{value:g} days"


def show_overview():
    overall = m["overall"]
    a, b, c, d = st.columns(4)
    a.metric("Total bookings", f"{overall['bookings']:,}")
    b.metric("Median waiting time", fmt_days(overall["wait_median"]))
    c.metric("No-show rate", fmt_pct(overall["noshow_rate"]))
    d.metric("Capacity utilisation", fmt_pct(overall["utilisation"]))

    e, f, g, h = st.columns(4)
    e.metric("Attended", f"{overall['attended']:,}")
    f.metric("No-shows", f"{overall['no_show']:,}")
    g.metric("Cancelled", f"{overall['cancelled']:,}")
    h.metric("Cancellation rate", fmt_pct(overall["cancel_rate"]))

    st.subheader("Service overview")
    service_df = pd.DataFrame(m["services"])
    if not service_df.empty:
        display = service_df[["service", "bookings", "wait_median", "noshow_rate", "cancel_rate", "utilisation"]].copy()
        display.columns = ["Service", "Bookings", "Median wait (days)", "No-show (%)", "Cancelled (%)", "Capacity use (%)"]
        st.dataframe(display, use_container_width=True, hide_index=True)

    left, right = st.columns(2)
    with left:
        st.subheader("Median waiting time by service")
        if not service_df.empty:
            chart = service_df.set_index("service")[["wait_median"]].rename(columns={"wait_median": "Days"})
            st.bar_chart(chart, use_container_width=True)
    with right:
        st.subheader("Capacity utilisation by service")
        if not service_df.empty:
            chart = service_df.set_index("service")[["utilisation"]].rename(columns={"utilisation": "Utilisation (%)"})
            st.bar_chart(chart, use_container_width=True)

    st.subheader("Key findings")
    for note in findings:
        st.markdown(f"- {note}")


def show_service_analysis():
    st.subheader("Service-level analysis")
    services = [x["service"] for x in m["services"]]
    selected = st.selectbox("Select service", services)
    row = next(x for x in m["services"] if x["service"] == selected)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Bookings", f"{row['bookings']:,}")
    c2.metric("Mean wait", fmt_days(row["wait_mean"]))
    c3.metric("Median wait", fmt_days(row["wait_median"]))
    c4.metric("90th percentile", fmt_days(row["wait_p90"]))

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Attended", f"{row['attended']:,}")
    c6.metric("No-show rate", fmt_pct(row["noshow_rate"]))
    c7.metric("Cancellation rate", fmt_pct(row["cancel_rate"]))
    c8.metric("Capacity use", fmt_pct(row["utilisation"]))

    service_records = [r for r in result.records if r["service"] == selected]
    bucket_counts = pd.Series([r["bucket"] for r in service_records if r["bucket"]]).value_counts()
    st.markdown("**Waiting-time distribution**")
    if not bucket_counts.empty:
        ordered = {name: int(bucket_counts.get(name, 0)) for name, _, _ in config.WAIT_BUCKETS}
        st.bar_chart(pd.Series(ordered, name="Bookings"))
    else:
        st.info("No valid waiting-time values for this service.")

    st.markdown("**Bookings for this service**")
    frame = pd.DataFrame(service_records)
    if not frame.empty:
        cols = ["id", "client", "req", "appt", "wait", "outcome", "slots"]
        frame = frame[cols].rename(columns={"id": "Booking ID", "client": "Client ref", "req": "Request date", "appt": "Appointment date", "wait": "Wait days", "outcome": "Outcome", "slots": "Weekly slots"})
        st.dataframe(frame, use_container_width=True, hide_index=True)

    st.subheader("Wait duration and missed appointments")
    effect = m["wait_effect"]
    effect_df = pd.DataFrame([
        {"Wait group": f"{effect['threshold']} days or less", "No-show (%)": effect["short"]["noshow"], "Cancelled (%)": effect["short"]["cancel"]},
        {"Wait group": f"More than {effect['threshold']} days", "No-show (%)": effect["long"]["noshow"], "Cancelled (%)": effect["long"]["cancel"]},
    ]).set_index("Wait group")
    st.dataframe(effect_df, use_container_width=True)
    st.caption("These are descriptive associations, not proof that longer waits cause missed appointments.")


def show_records():
    st.subheader("Appointment records")
    frame = pd.DataFrame(result.records)
    if frame.empty:
        st.info("No appointment records found.")
        return
    f1, f2 = st.columns(2)
    service_options = ["All"] + sorted(frame["service"].dropna().unique().tolist())
    outcome_options = ["All"] + sorted(frame["outcome"].dropna().unique().tolist())
    with f1:
        service_filter = st.selectbox("Filter by service", service_options)
    with f2:
        outcome_filter = st.selectbox("Filter by outcome", outcome_options)
    if service_filter != "All":
        frame = frame[frame["service"] == service_filter]
    if outcome_filter != "All":
        frame = frame[frame["outcome"] == outcome_filter]
    display_cols = ["id", "client", "service", "req", "appt", "wait", "outcome", "slots"]
    display = frame[display_cols].rename(columns={"id": "Booking ID", "client": "Client ref", "service": "Service", "req": "Request date", "appt": "Appointment date", "wait": "Wait days", "outcome": "Outcome", "slots": "Weekly capacity"})
    st.caption(f"Showing {len(display):,} records")
    st.dataframe(display, use_container_width=True, hide_index=True)
    st.download_button(
        "Download filtered records as CSV",
        data=display.to_csv(index=False).encode("utf-8"),
        file_name="accessnexus_appointment_records.csv",
        mime="text/csv",
    )

    st.divider()
    st.subheader("Update appointment outcome")
    eligible = [r for r in result.records if r["outcome"] in (config.SCHEDULED, "No record", "Unknown")]
    if eligible:
        options = {f"{r['id']} · {r['service']} · {r['appt'] or 'No date'}": r["id"] for r in eligible}
        with st.form("outcome_form"):
            chosen_label = st.selectbox("Booking", list(options))
            outcome = st.selectbox("New outcome", list(config.KNOWN_OUTCOMES))
            submitted = st.form_submit_button("Save outcome", type="primary")
        if submitted:
            try:
                with _lock:
                    mongo_store.insert_attendance(db, {
                        "booking_id": options[chosen_label],
                        "outcome": outcome,
                        "outcome_date": pd.Timestamp.now().date().isoformat(),
                    })
                st.success(f"Outcome updated for {options[chosen_label]}.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not update outcome: {exc}")
    else:
        st.info("There are no pending bookings that need an outcome update.")


def show_data_quality():
    st.subheader("Source data profile")
    for source, details in profile.items():
        with st.expander(f"{source.title()} · {details['rows']:,} rows", expanded=True):
            st.write("Columns:", ", ".join(details["columns"]))
            st.metric("Duplicate rows", details["duplicate_rows"])
            missing = pd.DataFrame([{"Column": k, "Blank values": v} for k, v in details["missing_by_column"].items()])
            st.dataframe(missing, use_container_width=True, hide_index=True)
    st.subheader("Cleaning and validation issues")
    issue_df = pd.DataFrame(result.issues)
    if not issue_df.empty:
        issue_df = issue_df.rename(columns={"issue": "Issue", "records": "Records", "handling": "How it is handled"})
        st.dataframe(issue_df, use_container_width=True, hide_index=True)
    st.subheader("Pandas / NumPy summary")
    summary = analytics.pandas_summary(result.records)
    a, b, c = st.columns(3)
    a.metric("Average wait", fmt_days(summary["average_wait_days"]))
    b.metric("Median wait", fmt_days(summary["median_wait_days"]))
    c.metric("Wait standard deviation", fmt_days(summary["wait_std_days"]))
    st.caption("The summary is calculated from the cleaned appointment records using Pandas and NumPy.")


def show_add_appointment():
    st.subheader("Add a new appointment")
    st.write("New records are saved in MongoDB Atlas, then the cleaning pipeline and analytics are refreshed.")
    with st.form("add_appointment_form", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            service = st.selectbox("Service", list(config.SERVICE_ALIASES))
            client_ref = st.text_input("Client reference", placeholder="e.g. C1501", max_chars=20)
            request_date = st.date_input("Request date")
        with col2:
            appointment_date = st.date_input("Appointment date")
            outcome = st.selectbox("Initial outcome", [config.SCHEDULED, *config.KNOWN_OUTCOMES])
        submitted = st.form_submit_button("Add appointment", type="primary")
    if submitted:
        payload = {
            "service": service,
            "client_ref": client_ref,
            "request_date": request_date.isoformat(),
            "appointment_date": appointment_date.isoformat(),
            "outcome": outcome,
        }
        try:
            # Reuse the project's validation/ID logic in a temporary CSV workspace,
            # then persist the new source rows in MongoDB (never in local app storage).
            with _lock:
                temp_dir = Path(tempfile.mkdtemp(prefix="accessnexus-validate-"))
                mongo_store.export_sources_to_csv(db, temp_dir)
                created = ingest.add_appointment(temp_dir, payload)
                with (temp_dir / "requests.csv").open(newline="", encoding="utf-8") as handle:
                    rows = list(csv.DictReader(handle))
                new_request = rows[-1]
                mongo_store.insert_request(db, new_request)
                if outcome != config.SCHEDULED:
                    with (temp_dir / "attendance.csv").open(newline="", encoding="utf-8") as handle:
                        attendance_rows = list(csv.DictReader(handle))
                    mongo_store.insert_attendance(db, attendance_rows[-1])
            st.success(f"Appointment {created['booking_id']} added. Waiting time: {created['wait_days']} days.")
            st.rerun()
        except ingest.ValidationError as exc:
            st.error(str(exc))
        except Exception as exc:
            st.error(f"Could not add appointment: {exc}")


if page == "Live Dashboard":
    show_overview()
elif page == "Service Analysis":
    show_service_analysis()
elif page == "Appointment Records":
    show_records()
elif page == "Data Quality":
    show_data_quality()
else:
    show_add_appointment()

st.sidebar.divider()
st.sidebar.caption(f"Data refreshed: {pd.Timestamp.now().strftime('%d %b %Y, %I:%M %p')}")
st.sidebar.caption("AccessNexus · MongoDB Atlas college demonstration")
