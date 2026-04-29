"""Personalized message generator for referral DMs."""
import random
from config import (
    YOUR_NAME, YOUR_ROLE, YOUR_LINKEDIN,
    YOUR_COLLEGE, YOUR_CGPA, YOUR_DSA,
    YOUR_INTERNSHIP, YOUR_HACKATHONS, YOUR_STACK,
)

OPENERS = [
    "I came across your profile while exploring opportunities at {company}.",
    "Saw your profile while researching {company} – your work looks really interesting.",
    "Your profile stood out while I was looking into the engineering team at {company}.",
    "I was exploring {company}'s tech team on LinkedIn and found your profile.",
]

# Bug was here: {role} was never passed to .format() — fixed by removing the placeholder
BODY_VARIANTS = [
    (
        "I'm a backend developer at {company}'s level of scale — "
        "currently interning at 314e Corporation working on ETL pipelines and SQL optimization. "
        "Stack: Python, Django, FastAPI, Celery, Docker."
    ),
    (
        "I'm a final-year CS student at IIIT Una (CGPA 8.14) with backend internship experience "
        "(Django, FastAPI, Celery) and 1000+ DSA problems solved. "
        "I'd love to bring that to a team like {company}."
    ),
    (
        "Quick background: final-year B.Tech CS @ IIIT Una, SWE intern at 314e Corporation, "
        "strong in Python/Django/FastAPI, and an active competitive programmer (CodeChef 3-star). "
        "I think I'd be a good fit at {company}."
    ),
    (
        "I've been actively building backend systems — REST APIs with Django, async tasks with Celery, "
        "ETL pipelines, Docker deployments. Won 1st place at E-Summit Hackathon out of 100+ teams. "
        "Really excited by the kind of engineering {company} does."
    ),
]

ASKS = [
    "If there's a suitable opening, would you be open to a referral? Happy to share my resume.",
    "Would you be comfortable referring me if there's a role that fits? No pressure at all.",
    "If you know of any backend openings, I'd genuinely appreciate a referral. Happy to send across my resume.",
    "If there's a fit, a referral from someone on the team would mean a lot. Happy to share my resume anytime.",
]

WARM_DM = """Hi {name},

{opener}

I'm {your_name} — {your_role}.

{body}

{ask}

Thanks a lot!
{your_name}
{your_linkedin}"""

FOLLOWUP = """Hi {name},

Just following up on my earlier message — no worries if it's not the right fit or time.

If a backend role opens up at {company}, I'd really appreciate a referral. Happy to send my resume.

Thanks again!
{your_name}"""

COLD_APPLY = """Hi {name},

I recently applied for a backend role at {company} and noticed you're on the engineering team.

I'm {your_name} — final-year B.Tech CS at IIIT Una, currently interning at 314e Corporation on backend pipelines \
(Python, Django, FastAPI, Celery). Also placed 1st at E-Summit Hackathon out of 100+ teams.

Would love to hear a bit about the team's work if you have 5 minutes. No pressure either way!

Thanks,
{your_name}
{your_linkedin}"""


def referral_dm(name: str, company: str) -> str:
    return WARM_DM.format(
        name=name,
        opener=random.choice(OPENERS).format(company=company),
        your_name=YOUR_NAME,
        your_role=YOUR_ROLE,
        body=random.choice(BODY_VARIANTS).format(company=company),
        ask=random.choice(ASKS),
        your_linkedin=YOUR_LINKEDIN,
    )


def followup_dm(name: str, company: str) -> str:
    return FOLLOWUP.format(name=name, company=company, your_name=YOUR_NAME)


def cold_apply_dm(name: str, company: str) -> str:
    return COLD_APPLY.format(
        name=name,
        company=company,
        your_name=YOUR_NAME,
        your_role=YOUR_ROLE,
        your_linkedin=YOUR_LINKEDIN,
    )


def print_message(msg_type: str, name: str, company: str):
    generators = {
        "referral": referral_dm,
        "followup": followup_dm,
        "cold":     cold_apply_dm,
    }
    fn = generators.get(msg_type, referral_dm)
    msg = fn(name, company)
    print("\n" + "─" * 60)
    print(msg)
    print("─" * 60)
    return msg
