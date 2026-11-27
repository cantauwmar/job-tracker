import os
from enum import Enum
from sqlalchemy import Column, Integer, String, Float, Text, Date, Enum as SQLEnum, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from harness.paths import get_db_path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = f"sqlite:///{get_db_path()}"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class JobType(str, Enum):
    IT_STUDENT = "IT-Werkstudent"
    MINIJOB = "Standard-Minijob"
    NON_IT_STUDENT = "Werkstudent (Non-IT)"
    OTHER = "Sonstige"
    NA = "Nicht angegeben"

class ApplicationStatus(str, Enum):
    DRAFT = "Entwurf"
    FOLLOW_UP = "Follow-Up"
    APPLIED = "Beworben"
    FIRST_ROUND = "Erstgespräch"
    TECH_INTERVIEW = "Tech-Interview"
    OFFER = "Zusage"
    REJECTED = "Absage"

class Application(Base):
    __tablename__ = "applications"

    id = Column(Integer, primary_key=True, index=True)
    company = Column(String(255), nullable=False)
    position = Column(String(255), nullable=False)
    job_type = Column(SQLEnum(JobType), default=JobType.IT_STUDENT, nullable=False)
    status = Column(SQLEnum(ApplicationStatus), default=ApplicationStatus.DRAFT, nullable=False)
    # NULL-Werte erlaubt, da Info bei vielen Stellenbeschreibungen erst im Gespräch geklärt wird
    hourly_wage = Column(Float)
    hours_per_week = Column(String(50))
    location = Column(String(255))
    distance = Column(String(255))
    contact = Column(String(255))
    job_url = Column(Text)
    applied_date = Column(Date)
    notes = Column(Text)

    def _analysis(self) -> dict:
        cache = getattr(self, "_cached_analysis", None)
        sig = (self.company, self.position, self.job_type, self.hourly_wage, self.location, self.notes, self.job_url)
        if cache is None or getattr(self, "_cached_analysis_sig", None) != sig:
            from harness.matcher import analyze_application
            jt_val = self.job_type.value if hasattr(self.job_type, "value") else str(self.job_type or "")
            cache = analyze_application(
                company=self.company or "",
                position=self.position or "",
                job_type=jt_val,
                hourly_wage=self.hourly_wage,
                location=self.location or "",
                notes=self.notes or "",
                job_url=self.job_url or "",
            )
            self._cached_analysis = cache
            self._cached_analysis_sig = sig
        return cache

    @property
    def is_agency(self) -> bool:
        return self._analysis()["is_agency"]

    @property
    def match_score(self) -> int:
        return self._analysis()["match_score"]

    @property
    def match_tier(self) -> str:
        return self._analysis()["match_tier"]

    @property
    def score_breakdown(self) -> str:
        return self._analysis()["score_breakdown"]

    @property
    def score_items(self) -> list:
        return self._analysis()["score_items"]

    @property
    def matched_skills(self) -> list:
        return self._analysis()["matched_skills"]

    @property
    def extra_skills(self) -> list:
        return self._analysis()["extra_skills"]

def init_db():
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

