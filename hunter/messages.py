"""Dynamic personalized LinkedIn DM & connection-note generator."""
import random
from config_loader import load_profile


def _pf() -> dict:
    p = load_profile(exit_on_missing=False)
    skills = ", ".join((p.get("skills") or [])[:5]) or "Python, SQL, REST APIs"
    return {
        "name": p.get("name") or "Candidate",
        "role": p.get("current_role") or "Software Engineer",
        "linkedin": p.get("linkedin_url") or "",
        "exp": p.get("total_experience_years", 1),
        "skills": skills,
    }


OPENERS = [
    "I came across your profile while exploring opportunities at {company}.",
    "Saw your profile while researching {company} — your team's work looks really interesting.",
    "I was exploring {company}'s engineering team on LinkedIn and found your profile.",
]

ASKS = [
    "If there's a suitable opening, would you be open to a referral? Happy to share my resume.",
    "Would you be comfortable referring me if there's a role that fits? No pressure at all.",
    "If you know of any openings that match, I'd genuinely appreciate a referral.",
]


def referral_dm(name: str, company: str, job_role: str = "") -> str:
    pf = _pf()
    first = (name or "there").split()[0]
    role = job_role or pf["role"]
    opener = random.choice(OPENERS).format(company=company)
    ask = random.choice(ASKS)
    return (
        f"Hi {first},\n\n"
        f"{opener}\n\n"
        f"I'm {pf['name']} — {pf['role']} ({pf['exp']} yrs experience in {pf['skills']}). "
        f"I'm very interested in {role} roles at {company}.\n\n"
        f"{ask}\n\n"
        f"Thanks!\n{pf['name']}\n{pf['linkedin']}"
    ).strip()


def followup_dm(name: str, company: str, job_role: str = "") -> str:
    pf = _pf()
    first = (name or "there").split()[0]
    role = job_role or pf["role"]
    return (
        f"Hi {first},\n\n"
        f"Just following up on my earlier message — no worries if it's a busy week.\n\n"
        f"If a {role} opening fits at {company}, I'd really appreciate a referral or quick pointer. Happy to send my resume.\n\n"
        f"Thanks again!\n{pf['name']}"
    ).strip()


def cold_apply_dm(name: str, company: str, job_role: str = "") -> str:
    pf = _pf()
    first = (name or "there").split()[0]
    role = job_role or pf["role"]
    return (
        f"Hi {first},\n\n"
        f"I recently applied for the {role} role at {company} and wanted to connect.\n\n"
        f"I'm {pf['name']} with {pf['exp']} years of experience in {pf['skills']}. "
        f"Would love to learn more about the team's work if you have a minute.\n\n"
        f"Thanks,\n{pf['name']}\n{pf['linkedin']}"
    ).strip()


def print_message(msg_type: str, name: str, company: str, job_role: str = "") -> str:
    fn = {"referral": referral_dm, "followup": followup_dm, "cold": cold_apply_dm}.get(msg_type, referral_dm)
    msg = fn(name, company, job_role)
    print("\n" + "-" * 60 + "\n" + msg + "\n" + "-" * 60)
    return msg
