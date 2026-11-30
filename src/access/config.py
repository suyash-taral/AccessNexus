"""Central configuration: paths, service taxonomy, label aliases and analysis parameters."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
DB_PATH = OUTPUT_DIR / "access.db"
DASHBOARD_PATH = OUTPUT_DIR / "dashboard.html"
TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "dashboard.html"

REQUESTS_CSV = DATA_DIR / "requests.csv"
ATTENDANCE_CSV = DATA_DIR / "attendance.csv"
CAPACITY_CSV = DATA_DIR / "capacity.csv"

# Canonical service category -> accepted normalised aliases (lower-case, punctuation removed)
SERVICE_ALIASES = {
    "Food Assistance": ["food assistance", "food assist", "food pantry"],
    "Housing Support": ["housing support", "housing", "housing supp"],
    "Legal Aid": ["legal aid", "legal"],
    "Mental Health Counselling": [
        "mental health counselling", "mental health counseling", "mh counselling",
        "counselling", "counseling", "mental health",
    ],
    "Employment Support": ["employment support", "employment", "job support"],
    "Benefits Enrolment": ["benefits enrolment", "benefits enrollment", "benefits", "benefit enrolment"],
}
UNMAPPED = "Unmapped / missing"

OUTCOME_ALIASES = {
    "Attended": ["attended", "attd", "present", "completed"],
    "No-show": ["no show", "noshow", "ns", "dna", "did not attend"],
    "Cancelled": ["cancelled", "canceled", "cxl", "cancel"],
}
KNOWN_OUTCOMES = ("Attended", "No-show", "Cancelled")

# Appointments added through the web app before they happen: status "Pending", outcome "Scheduled".
# A scheduled booking holds a slot (counts toward utilisation) but is not in any rate denominator.
PENDING_STATUS = "Pending"
SCHEDULED = "Scheduled"
CLIENT_REF_PATTERN = r"^[A-Za-z0-9_-]{1,20}$"

# Date formats tried in order. Ambiguous dd/mm/yyyy is read day-first (Indian / UK convention).
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d %b %Y", "%d-%m-%Y")

# Waiting-interval buckets (label, min days, max days inclusive)
WAIT_BUCKETS = (
    ("0-3 days", 0, 3),
    ("4-7 days", 4, 7),
    ("8-14 days", 8, 14),
    ("15-30 days", 15, 30),
    ("31+ days", 31, 10**6),
)
LONG_WAIT_DAYS = 14          # threshold used to compare short vs long waits
FUZZY_CUTOFF = 0.8           # difflib similarity needed to accept a typo match
MIN_WEEK_RECORDS = 5         # weekly trend points need at least this many known outcomes
