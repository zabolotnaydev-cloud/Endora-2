"""
ENDO — Premium Client Space (full-stack backend)

FastAPI + SQLite (via SQLModel). Real persistence, real endpoints —
this is not a static mockup. All clinical figures are generated at
seed time for demonstration; they are not real patient data.

Run:
    pip install -r requirements.txt
    python main.py
Then open http://localhost:8000
"""

import json
import os
import random
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlmodel import SQLModel, Field, Session, create_engine, select

# ----------------------------------------------------------------------
# Database setup
# ----------------------------------------------------------------------
# On Vercel, only /tmp is writable, and it does not persist between cold
# starts — the app re-seeds on each cold start there. Locally, endo.db sits
# next to main.py and persists normally across restarts.
if os.environ.get("VERCEL"):
    DATABASE_URL = "sqlite:////tmp/endo.db"
else:
    DATABASE_URL = "sqlite:///./endo.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


def get_session():
    with Session(engine) as session:
        yield session


# ----------------------------------------------------------------------
# Models
# ----------------------------------------------------------------------
class Profile(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    age: int
    city: str
    occupation: str
    diagnosed_label: str
    referral_path: str
    cycle_length_days: int
    treatment: str
    checkup_frequency: str
    primary_goal: str
    journal_entries_logged: int = 0
    medication_adherence_pct: int = 94
    care_team: str = "[]"  # JSON list of {name, role}


class ClinicalSession(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    month: str            # 'Jan'..'Jun'
    order_idx: int
    date_label: str        # 'Jan 9'
    phase: str              # pre|during|inter|post
    primary_exam: str       # tvus|mri|gyn
    pain: float
    lesion_mm: float
    mobility_score: float


class ExamResult(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="clinicalsession.id")
    exam_type: str   # tvus | mri | gyn
    metric: str      # region or finding name
    value: float


class Feedback(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="clinicalsession.id")
    doctor_note: str
    ai_note: str


class JournalEntry(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    entry_date: str  # 'YYYY-MM-DD'
    pain_level: int
    meds_json: str   # JSON list of {name, taken}
    symptoms_json: str  # JSON list of strings
    on_period: bool = False
    note: str = ""
    flagged: bool = False
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class CommunityPost(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    author: str
    category: str
    body: str
    likes: int = 0
    replies: int = 0
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class Clinic(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    area: str
    lat: float
    lng: float
    tags_json: str
    icon: str
    grad1: str
    grad2: str
    is_home: bool = False
    photo_url: Optional[str] = None
    photo_credit: Optional[str] = None


class Lesson(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    group_name: str
    order_idx: int
    title: str
    description: str
    duration: str
    body: str


class GlossaryTerm(SQLModel, table=True):
    __table_args__ = {"extend_existing": True}
    id: Optional[int] = Field(default=None, primary_key=True)
    term: str
    definition: str


# ----------------------------------------------------------------------
# Request/response schemas
# ----------------------------------------------------------------------
class JournalEntryIn(BaseModel):
    entry_date: str
    pain_level: int
    meds: List[dict]
    symptoms: List[str]
    on_period: bool = False
    note: str = ""


class CommunityPostIn(BaseModel):
    author: str = "You"
    category: str
    body: str


class ProfileUpdate(BaseModel):
    primary_goal: Optional[str] = None
    cycle_length_days: Optional[int] = None


# ----------------------------------------------------------------------
# Seeding
# ----------------------------------------------------------------------
REGIONS = ["Right ovary mobility", "Left ovary mobility", "Pouch of Douglas", "Rectovaginal septum", "Bladder wall"]
FINDINGS = ["Tenderness", "Nodularity", "Uterine mobility", "Adnexal fullness"]
MONTHS = [
    ("Jan", "Jan 9", "during", "tvus", 7.0, 18.0, 4.0),
    ("Feb", "Feb 14", "inter", "tvus", 3.0, 17.0, 5.0),
    ("Mar", "Mar 11", "pre", "mri", 6.0, 19.0, 4.0),
    ("Apr", "Apr 15", "during", "tvus", 8.0, 17.0, 5.0),
    ("May", "May 20", "post", "gyn", 4.0, 16.0, 6.0),
    ("Jun", "Jun 14", "inter", "tvus", 2.0, 15.0, 6.0),
]


def seed_database():
    with Session(engine) as session:
        existing = session.exec(select(Profile)).first()
        if existing:
            return  # already seeded

        rng = random.Random(42)  # fixed seed -> reproducible generated data

        profile = Profile(
            name="Elena Voss", age=29, city="Brooklyn, NY", occupation="Freelance graphic designer",
            diagnosed_label="Nov 2025 · Stage III (rASRM)",
            referral_path="Prioritized by risk score → specialist",
            cycle_length_days=27, treatment="Combined hormonal therapy",
            checkup_frequency="Every 3 months",
            primary_goal="Know if a symptom needs urgent attention",
            journal_entries_logged=148, medication_adherence_pct=94,
            care_team=json.dumps([
                {"name": "Dr. Carla Méndez", "role": "Medical director, OB-GYN"},
                {"name": "Dr. Raj Shah", "role": "Sonographer, endometriosis mapping"},
                {"name": "Nadia Park, NP", "role": "Nurse practitioner, day-to-day contact"},
            ]),
        )
        session.add(profile)

        doctor_notes = {
            "Jan": "First mapped session after diagnosis. Baseline established across all five regions — nothing here yet to compare against, so treat these numbers as a starting point.",
            "Feb": "Intermenstrual scan came back calmer than January, as expected outside the menstrual window. Continuing to build out the baseline.",
            "Mar": "Added an MRI this cycle to get a clearer look at the rectovaginal septum before starting hormonal therapy. Findings support starting treatment.",
            "Apr": "First scan since starting hormonal therapy. Some regions still catching up to treatment — not unusual this early.",
            "May": "Gynecological exam only this cycle — no new tenderness on exam, consistent with the imaging trend.",
            "Jun": "Overall trend is stable to improving. Pouch of Douglas mobility has held steady across the last three sessions — no new evidence of obliteration. Continue current hormonal regimen; we'll re-image after your next cycle if pain scores rise.",
        }
        ai_notes = {
            "Jan": "Baseline recorded. No prior sessions to compare against yet.",
            "Feb": "Reported pain tracked closely with imaging severity this cycle — no mismatch worth flagging.",
            "Mar": "MRI findings and reported pain are broadly consistent this session.",
            "Apr": "Reported pain ran higher than imaging alone would suggest this cycle — worth mentioning at your next visit.",
            "May": "Exam findings and reported symptoms are aligned this month.",
            "Jun": "Reported pain around the menstrual phase has run higher than the ultrasound findings alone would suggest for two consecutive cycles — a pattern worth flagging at your next visit rather than waiting three months.",
        }

        session.flush()

        for idx, (month, date_label, phase, primary_exam, pain, lesion, mobility) in enumerate(MONTHS):
            cs = ClinicalSession(
                month=month, order_idx=idx, date_label=date_label, phase=phase,
                primary_exam=primary_exam, pain=pain, lesion_mm=lesion, mobility_score=mobility,
            )
            session.add(cs)
            session.flush()

            # Generate results for EVERY exam type, for EVERY month —
            # so any exam type can be inspected for any session.
            for region in REGIONS:
                base = rng.uniform(2.2, 4.5) - idx * 0.12
                session.add(ExamResult(session_id=cs.id, exam_type="tvus", metric=region,
                                        value=round(max(0.4, min(5, base)), 2)))
            for region in REGIONS:
                base = rng.uniform(1.8, 4.2) - idx * 0.10
                session.add(ExamResult(session_id=cs.id, exam_type="mri", metric=region,
                                        value=round(max(0.3, min(5, base)), 2)))
            for finding in FINDINGS:
                base = rng.uniform(1.5, 3.8) - idx * 0.15
                session.add(ExamResult(session_id=cs.id, exam_type="gyn", metric=finding,
                                        value=round(max(0.2, min(5, base)), 2)))

            session.add(Feedback(session_id=cs.id, doctor_note=doctor_notes[month], ai_note=ai_notes[month]))

        # Journal entries — last 21 days generated, plus a few flagged for review
        today = date(2026, 7, 21)
        for i in range(21):
            d = today - timedelta(days=i)
            pain = rng.choice([1, 2, 2, 3, 3, 4, 5, 6, 7]) if d.day not in (7, 19) else 0
            meds = [
                {"name": "Combined hormonal pill · morning", "taken": rng.random() > 0.08},
                {"name": "Naproxen, as needed", "taken": pain >= 5 and rng.random() > 0.3},
                {"name": "Magnesium supplement · evening", "taken": rng.random() > 0.15},
            ]
            symptoms = rng.sample(["Bloating", "Fatigue", "Cramping", "Nausea", "Lower back pain"], k=rng.randint(0, 2))
            on_period = d.day in (1, 2, 3, 4, 5)
            entry = JournalEntry(
                entry_date=d.isoformat(), pain_level=pain, meds_json=json.dumps(meds),
                symptoms_json=json.dumps(symptoms), on_period=on_period,
                note="Pain eased by early afternoon after the pill. Still tired most of the day." if i == 0 else "",
                flagged=pain >= 6,
            )
            session.add(entry)

        # Community posts
        posts = [
            ("M., 31 · Chicago", "pain", "Does anyone else get worse cramping the day before their period, not during? My scans always land on day 2\u20133, so I worry it's not catching the worst of it.", 32, 14),
            ("S., 26 · New York", "new", "Got my results back this week after two years of being told it was \u201cjust bad periods.\u201d Relieved and angry at the same time. How long until the tracking started feeling like less of a chore?", 58, 21),
            ("E., 29 · Brooklyn", "wins", "Eight months into hormonal therapy and my last two scans came back stable. First time a check-up felt boring instead of scary \u2014 I'll take it.", 47, 9),
            ("R., 34 · Austin", "fertility", "Starting to think about IVF timing around my treatment plan. Has anyone paused hormonal therapy for a retrieval cycle and how did your team handle the gap in monitoring?", 29, 17),
        ]
        for author, cat, body, likes, replies in posts:
            session.add(CommunityPost(author=author, category=cat, body=body, likes=likes, replies=replies))

        # Clinics — real Buenos Aires gynecology / women's health centres.
        # Photos are hotlinked from Wikimedia Commons (Special:FilePath — Wikimedia's
        # stable, license-compliant hotlinking endpoint) with credit; CEGYR has no
        # confirmed free-licensed photo, so it falls back to the generated icon.
        WM = "https://commons.wikimedia.org/wiki/Special:FilePath/"
        clinics = [
            ("Hospital Italiano de Buenos Aires — Ginecología y Obstetricia", "Almagro, CABA", -34.6066, -58.4250,
             ["Teaching hospital", "Endometriosis imaging"], "🏥", "#8C7FB9", "#584A86", True,
             WM + "Hospital-italiano-buenos-aires.jpg?width=400", "Wikimedia Commons"),
            ("Hospital Rivadavia — Ginecología", "Palermo, CABA", -34.5851, -58.4020,
             ["Public hospital", "Founded as Hospital de Mujeres (1774)"], "🏥", "#D9A9C6", "#B983A8", False,
             WM + "Hospital_rivadavia_gcba_2017.jpg?width=400", "Gob. Ciudad de Buenos Aires · CC BY 2.5 AR · Wikimedia Commons"),
            ("Hospital Británico de Buenos Aires", "Constitución, CABA", -34.6255, -58.3805,
             ["Surgical gynecology"], "🩺", "#8FB0A8", "#6F9E8C", False,
             WM + "Hospital_Brit%C3%A1nico_Central_(fachada).jpg?width=400", "CC BY 3.0 · Wikimedia Commons"),
            ("Hospital Fernández — Ginecología", "Palermo, CABA", -34.5885, -58.4130,
             ["Public hospital", "General gynecology"], "🏥", "#C97B62", "#D9A9C6", False,
             WM + "Hospital_fernandez_buenosaires.jpg?width=400", "Wikimedia Commons"),
            ("Hospital de Clínicas \"José de San Martín\"", "Balvanera, CABA", -34.5989, -58.3980,
             ["Teaching hospital", "University of Buenos Aires"], "🏥", "#584A86", "#8C7FB9", False,
             WM + "Hospital_de_Cl%C3%ADnicas_de_Buenos_Aires_(Av._C%C3%B3rdoba).JPG?width=400", "Wikimedia Commons"),
            ("CEGYR — Centro de Estudios en Ginecología y Reproducción", "Balvanera / Tribunales, CABA", -34.6015, -58.3840,
             ["Reproductive medicine", "Fertility"], "🧬", "#8C7FB9", "#D9A9C6", False,
             None, None),
        ]
        for name, area, lat, lng, tags, icon, g1, g2, home, photo_url, photo_credit in clinics:
            session.add(Clinic(name=name, area=area, lat=lat, lng=lng, tags_json=json.dumps(tags),
                                icon=icon, grad1=g1, grad2=g2, is_home=home,
                                photo_url=photo_url, photo_credit=photo_credit))

        # Lessons
        lessons = [
            ("Understanding your diagnosis", 0, "What Stage III actually means", "Reading your rASRM score without the jargon", "6 min",
             "Stage III means moderate endometriosis — deeper implants plus some scar tissue, often around an ovary. It describes how much tissue is involved, not how much pain you feel; the two do not always move together."),
            ("Understanding your diagnosis", 1, "How ultrasound mapping works", "Why the same regions get re-scanned each cycle", "8 min",
             "Endometriosis can look different depending on where you are in your cycle, so the same five pelvic regions are checked at every visit — before, during, and after your period."),
            ("Understanding your diagnosis", 2, "When an MRI gets added", "What it adds beyond ultrasound, and when it does not", "5 min",
             "MRI is added when ultrasound is inconclusive or when your team needs a clearer picture of deep or hard-to-reach areas. It is not a routine replacement for ultrasound."),
            ("Living with treatment", 0, "Hormonal therapy, week by week", "What is normal to feel in the first three months", "7 min",
             "Spotting, mild nausea, or mood shifts in the first few weeks are common and usually settle by month two or three."),
            ("Living with treatment", 1, "Building a flare-day plan", "A short checklist for your worst pain days", "4 min",
             "A flare-day plan is just three things decided in advance: which medication to take and when, who to message if it does not help, and what rest actually looks like for you that day."),
            ("Talking to your doctor", 0, "Bringing six months of data into a 12-minute visit", "How to use your chart to steer the conversation", "5 min",
             "Before your visit, glance at the Analysis tab and note anything that changed — a new symptom, a pattern by cycle phase, a month that felt worse."),
            ("Talking to your doctor", 1, "Questions worth asking before surgery", "A short list built from patients who've been there", "6 min",
             "What will change if we wait three more months? What does recovery actually look like week by week? What happens if the surgery finds less — or more — than expected?"),
        ]
        for group, idx2, title, desc, dur, body in lessons:
            session.add(Lesson(group_name=group, order_idx=idx2, title=title, description=desc, duration=dur, body=body))

        # Glossary
        glossary = [
            ("Endometrioma", "A cyst on the ovary formed when endometrial-like tissue grows inside it — sometimes called a \u201cchocolate cyst\u201d for the dark fluid it contains."),
            ("Adenomyosis", "A related condition where tissue similar to the uterine lining grows into the muscular wall of the uterus, often causing heavier, more painful periods."),
            ("Pouch of Douglas", "The space behind the uterus and in front of the rectum — a common site for endometriosis lesions and adhesions, and one of the regions re-scanned at every visit."),
            ("Laparoscopy", "A minimally invasive surgery using a small camera, sometimes used to confirm and treat endometriosis directly when imaging alone is not conclusive."),
            ("rASRM staging", "A four-stage scoring system (I\u2013IV) doctors use to describe how extensive endometriosis is, based on what is seen during imaging or surgery."),
        ]
        for term, definition in glossary:
            session.add(GlossaryTerm(term=term, definition=definition))

        session.commit()


# ----------------------------------------------------------------------
# App
# ----------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    SQLModel.metadata.create_all(engine)
    seed_database()
    yield


app = FastAPI(title="ENDO Premium Client API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---- Profile ----
@app.get("/api/profile")
def get_profile(session: Session = Depends(get_session)):
    p = session.exec(select(Profile)).first()
    if not p:
        raise HTTPException(404, "Profile not found")
    d = p.model_dump()
    d["care_team"] = json.loads(p.care_team)
    return d


@app.put("/api/profile")
def update_profile(payload: ProfileUpdate, session: Session = Depends(get_session)):
    p = session.exec(select(Profile)).first()
    if payload.primary_goal is not None:
        p.primary_goal = payload.primary_goal
    if payload.cycle_length_days is not None:
        p.cycle_length_days = payload.cycle_length_days
    session.add(p)
    session.commit()
    session.refresh(p)
    d = p.model_dump()
    d["care_team"] = json.loads(p.care_team)
    return d


# ---- Analysis sessions ----
@app.get("/api/sessions")
def list_sessions(session: Session = Depends(get_session)):
    rows = session.exec(select(ClinicalSession).order_by(ClinicalSession.order_idx)).all()
    return [r.model_dump() for r in rows]


@app.get("/api/sessions/{month}/results")
def session_results(month: str, exam_type: str, session: Session = Depends(get_session)):
    cs = session.exec(select(ClinicalSession).where(ClinicalSession.month == month)).first()
    if not cs:
        raise HTTPException(404, "Session not found")
    results = session.exec(
        select(ExamResult).where(ExamResult.session_id == cs.id, ExamResult.exam_type == exam_type)
    ).all()
    return [{"metric": r.metric, "value": r.value} for r in results]


@app.get("/api/sessions/{month}/feedback")
def session_feedback(month: str, session: Session = Depends(get_session)):
    cs = session.exec(select(ClinicalSession).where(ClinicalSession.month == month)).first()
    if not cs:
        raise HTTPException(404, "Session not found")
    fb = session.exec(select(Feedback).where(Feedback.session_id == cs.id)).first()
    if not fb:
        raise HTTPException(404, "Feedback not found")
    return {"doctor_note": fb.doctor_note, "ai_note": fb.ai_note}


# ---- Journal ----
@app.get("/api/journal")
def list_journal(limit: int = 60, session: Session = Depends(get_session)):
    rows = session.exec(select(JournalEntry).order_by(JournalEntry.entry_date.desc()).limit(limit)).all()
    out = []
    for r in rows:
        d = r.model_dump()
        d["meds"] = json.loads(r.meds_json)
        d["symptoms"] = json.loads(r.symptoms_json)
        out.append(d)
    return out


@app.post("/api/journal")
def create_journal_entry(payload: JournalEntryIn, session: Session = Depends(get_session)):
    entry = JournalEntry(
        entry_date=payload.entry_date, pain_level=payload.pain_level,
        meds_json=json.dumps(payload.meds), symptoms_json=json.dumps(payload.symptoms),
        on_period=payload.on_period, note=payload.note, flagged=payload.pain_level >= 6,
    )
    session.add(entry)
    p = session.exec(select(Profile)).first()
    if p:
        p.journal_entries_logged += 1
        session.add(p)
    session.commit()
    session.refresh(entry)
    d = entry.model_dump()
    d["meds"] = payload.meds
    d["symptoms"] = payload.symptoms
    return d


# ---- Community ----
@app.get("/api/community")
def list_posts(session: Session = Depends(get_session)):
    rows = session.exec(select(CommunityPost).order_by(CommunityPost.id.desc())).all()
    return [r.model_dump() for r in rows]


@app.post("/api/community")
def create_post(payload: CommunityPostIn, session: Session = Depends(get_session)):
    post = CommunityPost(author=payload.author, category=payload.category, body=payload.body)
    session.add(post)
    session.commit()
    session.refresh(post)
    return post.model_dump()


@app.post("/api/community/{post_id}/like")
def like_post(post_id: int, delta: int = 1, session: Session = Depends(get_session)):
    post = session.get(CommunityPost, post_id)
    if not post:
        raise HTTPException(404, "Post not found")
    post.likes = max(0, post.likes + delta)
    session.add(post)
    session.commit()
    return {"id": post.id, "likes": post.likes}


# ---- Clinics ----
@app.get("/api/clinics")
def list_clinics(session: Session = Depends(get_session)):
    rows = session.exec(select(Clinic)).all()
    out = []
    for r in rows:
        d = r.model_dump()
        d["tags"] = json.loads(r.tags_json)
        out.append(d)
    return out


# ---- Lessons & glossary ----
@app.get("/api/lessons")
def list_lessons(session: Session = Depends(get_session)):
    rows = session.exec(select(Lesson).order_by(Lesson.group_name, Lesson.order_idx)).all()
    return [r.model_dump() for r in rows]


@app.get("/api/glossary")
def list_glossary(session: Session = Depends(get_session)):
    rows = session.exec(select(GlossaryTerm)).all()
    return [r.model_dump() for r in rows]


# ----------------------------------------------------------------------
# Serve frontend
# ----------------------------------------------------------------------
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def serve_index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
