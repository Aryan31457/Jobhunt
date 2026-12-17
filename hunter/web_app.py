#!/usr/bin/env python3
"""
web_app.py - Master Web UI & Control Dashboard for Hunter.
Zero external web-framework dependencies (stdlib ThreadingHTTPServer + modern SPA).
Includes:
- Safer-Limit Multi-Platform Job Extraction
- Free JD-Based Resume Customizer (PDF + DOCX download)
- Target-Company Contacts & Outreach Persons View
- Template-Based Email Outreach & Sent Mails History
- LinkedIn Automation & Screenshot Gallery
- Safer Rate-Limit, Profile, Resume & Template Settings
Run: python web_app.py --port 8501 --open
"""

import argparse
import base64
import contextlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import os
from pathlib import Path
import sys
import threading
import urllib.parse
import webbrowser

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config_loader import (
    APPLICATIONS_DIR,
    RESOURCE_DIR,
    TAILORED_RESUMES_DIR,
    find_resume_file,
    load_pipeline_config,
    load_profile,
    save_pipeline_config,
    save_profile,
)
from setup_auth import get_auth_status
from tracker import (
    delete_old_jobs,
    get_contacts,
    get_emails_sent,
    get_followups,
    get_jobs,
    get_leads,
    get_outreach_persons,
    get_stats,
    init_db,
    log,
    recent_activity,
    update_job_status,
)

init_db()

_TASK_LOCK = threading.Lock()
_TASK_STATE = {
    "running": False,
    "name": "",
    "started_at": "",
    "logs": "",
    "last_result": None,
    "error": "",
}


class _LogCapture(io.TextIOBase):
    def write(self, s: str) -> int:
        with _TASK_LOCK:
            _TASK_STATE["logs"] += s
            if len(_TASK_STATE["logs"]) > 60000:
                _TASK_STATE["logs"] = _TASK_STATE["logs"][-60000:]
        return len(s)


def _start_background_task(name: str, fn, *args, **kwargs) -> bool:
    with _TASK_LOCK:
        if _TASK_STATE["running"]:
            return False
        _TASK_STATE.update({
            "running": True,
            "name": name,
            "started_at": __import__("datetime").datetime.now().strftime("%H:%M:%S"),
            "logs": f"[*] Started: {name}\n",
            "last_result": None,
            "error": "",
        })

    def _runner():
        cap = _LogCapture()
        try:
            with contextlib.redirect_stdout(cap), contextlib.redirect_stderr(cap):
                res = fn(*args, **kwargs)
            with _TASK_LOCK:
                _TASK_STATE["last_result"] = res
                _TASK_STATE["logs"] += f"\n[+] Finished: {name}\n"
        except Exception as e:
            with _TASK_LOCK:
                _TASK_STATE["error"] = str(e)
                _TASK_STATE["logs"] += f"\n[!] Error: {e}\n"
        finally:
            with _TASK_LOCK:
                _TASK_STATE["running"] = False

    threading.Thread(target=_runner, daemon=True).start()
    return True


def _list_screenshots() -> list[str]:
    if not APPLICATIONS_DIR.exists():
        return []
    files = []
    for p in sorted(APPLICATIONS_DIR.rglob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True):
        files.append(str(p.relative_to(APPLICATIONS_DIR)).replace("\\", "/"))
    return files[:40]


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Hunter Master — Free Automated Job & Outreach Suite</title>
<style>
:root{--bg:#0b1120;--panel:#111827;--card:#1e293b;--border:#334155;--text:#f1f5f9;--muted:#94a3b8;--accent:#38bdf8;--green:#22c55e;--amber:#f59e0b;--red:#ef4444}
*{box-sizing:border-box} body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text);display:flex;min-height:100vh}
.sidebar{width:250px;background:var(--panel);border-right:1px solid var(--border);padding:20px 14px;display:flex;flex-direction:column;gap:8px;position:sticky;top:0;height:100vh}
.brand{font-size:20px;font-weight:800;letter-spacing:.3px;margin-bottom:4px;color:var(--accent)}
.sub{font-size:12px;color:var(--muted);margin-bottom:14px}
.nav-btn{background:transparent;border:1px solid transparent;color:var(--text);padding:10px 12px;border-radius:8px;text-align:left;cursor:pointer;font-size:14px;display:flex;align-items:center;gap:8px}
.nav-btn:hover{background:var(--card)} .nav-btn.active{background:#0ea5e922;border-color:var(--accent);color:var(--accent);font-weight:600}
.main{flex:1;padding:24px 28px;max-width:1460px;overflow-x:hidden}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:20px}
.kpi{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px}
.kpi .lbl{font-size:12px;color:var(--muted)} .kpi .val{font-size:24px;font-weight:700;margin-top:4px;color:var(--accent)}
.card{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:18px;margin-bottom:18px}
.row{display:flex;gap:12px;flex-wrap:wrap;align-items:center}
.col{flex:1;min-width:220px}
h1{margin:0 0 14px;font-size:24px} h3{margin:0 0 12px;font-size:16px;color:#e2e8f0}
button{background:var(--accent);color:#06121e;border:none;padding:8px 14px;border-radius:8px;font-weight:600;cursor:pointer;font-size:13px}
button:hover{opacity:.9} button.sec{background:var(--card);color:var(--text);border:1px solid var(--border)}
button.ok{background:var(--green);color:#04200e} button.warn{background:var(--amber);color:#1a1002} button.danger{background:var(--red);color:#fff}
button.sm{padding:4px 9px;font-size:12px}
input,select,textarea{width:100%;background:#0f172a;color:var(--text);border:1px solid var(--border);border-radius:8px;padding:8px 10px;font-size:13px;margin-top:4px}
label{font-size:12px;color:var(--muted);display:block;margin-bottom:8px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:9px 10px;border-bottom:1px solid var(--border);text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;position:sticky;top:0;background:var(--panel);z-index:1}
.table-wrap{max-height:480px;overflow:auto;border:1px solid var(--border);border-radius:8px}
.badge{display:inline-block;padding:2px 8px;border-radius:99px;font-size:11px;font-weight:600;background:#334155;color:#e2e8f0}
.badge.ok{background:#16a34a33;color:#4ade80} .badge.warn{background:#f59e0b33;color:#fbbf24} .badge.info{background:#0284c733;color:#38bdf8}
.logs{background:#020617;border:1px solid var(--border);border-radius:8px;padding:12px;font-family:Consolas,monospace;font-size:12px;white-space:pre-wrap;max-height:260px;overflow:auto;color:#cbd5e1}
.tab{display:none} .tab.active{display:block}
.pill-status{margin-top:auto;font-size:12px;color:var(--muted);border-top:1px solid var(--border);padding-top:12px}
a{color:var(--accent);text-decoration:none} a:hover{text-decoration:underline}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}
.shots img{width:100%;border-radius:8px;border:1px solid var(--border)}
</style>
</head>
<body>
<div class="sidebar">
  <div class="brand">🎯 Hunter Master</div>
  <div class="sub">100% Free Job, Resume &amp; Outreach Suite</div>
  <button class="nav-btn active" onclick="showTab('dash',this)">📊 Dashboard</button>
  <button class="nav-btn" onclick="showTab('jobs',this)">💼 Jobs &amp; Resumes</button>
  <button class="nav-btn" onclick="showTab('contacts',this)">👥 Contacts &amp; Outreach</button>
  <button class="nav-btn" onclick="showTab('email',this)">📧 Email &amp; Sent Mails</button>
  <button class="nav-btn" onclick="showTab('linkedin',this)">🔗 LinkedIn Automation</button>
  <button class="nav-btn" onclick="showTab('settings',this)">⚙️ Safety, Auth &amp; Config</button>
  <div class="pill-status" id="authMini">Loading status...</div>
</div>

<div class="main">
  <div class="card" id="taskBar" style="display:none">
    <div class="row" style="justify-content:space-between">
      <div><strong id="taskTitle">Running task...</strong> <span class="badge info" id="taskBadge">ACTIVE</span></div>
      <button class="sec" onclick="refreshAll()">Refresh Data</button>
    </div>
    <div class="logs" id="taskLogs" style="margin-top:10px"></div>
  </div>

  <!-- DASHBOARD -->
  <div id="tab-dash" class="tab active">
    <h1>📊 Master Dashboard</h1>
    <div class="grid" id="kpiGrid"></div>

    <div class="card">
      <h3>🚀 One-Click Full Automated Pipeline (Safe-Limit Scraper + JD Resume + Contacts + Outreach + Mail Report)</h3>
      <div class="row">
        <div class="col"><label>Track<select id="pipeTrack"><option value="all">All (SWE + QA)</option><option value="swe">SWE</option><option value="testing">Testing / QA</option></select></label></div>
        <div class="col"><label>Apply Mode<select id="pipeMode"><option value="auto" selected>Auto (Direct Apply)</option><option value="review">Review (Screenshots)</option></select></label></div>
        <div class="col"><label>Outreach Mode<select id="pipeOutreachMode"><option value="auto" selected>Live Auto Send</option><option value="review">Review / Dry-Run</option></select></label></div>
      </div>
      <div class="row" style="margin-top:8px">
        <label style="display:flex;align-items:center;gap:6px;width:auto"><input type="checkbox" id="pipeTailor" checked style="width:auto"> Customize Resumes (JD)</label>
        <label style="display:flex;align-items:center;gap:6px;width:auto"><input type="checkbox" id="pipeEmail" checked style="width:auto"> Run Email Outreach</label>
        <label style="display:flex;align-items:center;gap:6px;width:auto"><input type="checkbox" id="pipeLI" checked style="width:auto"> Run LinkedIn Outreach</label>
        <label style="display:flex;align-items:center;gap:6px;width:auto"><input type="checkbox" id="pipeReport" checked style="width:auto"> Send Email Report</label>
        <button class="ok" onclick="runPipeline()">▶ Run Master Pipeline</button>
        <button class="sec" onclick="checkOutcomes()">📬 Scan Gmail &amp; Instahyre</button>
        <button class="sec" onclick="sendReportNow()">📨 Email Update Report Now</button>
      </div>
    </div>

    <div class="card">
      <h3>⏰ Automatic Twice-Daily PC Scheduler (09:30 AM &amp; 05:30 PM Peak Windows)</h3>
      <div class="row" style="justify-content:space-between;margin-bottom:8px">
        <div id="schedStatus" style="font-size:13px;color:var(--muted)">Loading schedule status...</div>
        <div class="row">
          <button class="ok" onclick="installSchedule()">✅ Enable 2x Daily Auto-Run (09:30 &amp; 17:30)</button>
          <button class="danger" onclick="removeSchedule()">🛑 Disable Scheduler</button>
        </div>
      </div>
    </div>

    <div class="row">
      <div class="card col">
        <h3>🕐 Recent Activity</h3>
        <div class="table-wrap"><table><thead><tr><th>Date</th><th>Company</th><th>Contact</th><th>Action</th><th>Notes</th></tr></thead><tbody id="actBody"></tbody></table></div>
      </div>
      <div class="card col">
        <h3>⏰ Follow-ups Due</h3>
        <div class="table-wrap"><table><thead><tr><th>Company</th><th>Contact</th><th>Date</th></tr></thead><tbody id="fuBody"></tbody></table></div>
      </div>
    </div>
  </div>

  <!-- JOBS & RESUMES -->
  <div id="tab-jobs" class="tab">
    <h1>💼 Extracted Jobs, Safer Scraper &amp; JD Resume Customizer</h1>
    <div class="card">
      <div class="row">
        <div class="col"><label>Track<select id="jobTrack"><option value="all">All</option><option value="swe">SWE</option><option value="testing">Testing / QA</option></select></label></div>
        <div class="col"><label>Platforms (blank = all 7)<input id="jobPlatforms" placeholder="naukri,linkedin,indeed,instahyre,foundit,cutshort,wellfound"/></label></div>
        <div class="col" style="padding-top:12px">
          <button onclick="scrapeJobs()">🔍 Scrape New Jobs (Safe Limits)</button>
          <button class="sec" onclick="scrapeDeep()">🌐 Scrape Career Pages</button>
          <button class="ok" onclick="tailorAllResumes()">📄 Tailor Resumes for All Jobs</button>
          <button class="danger" onclick="purgeOldJobs()">🗑 Remove Jobs &gt; 7 Days</button>
        </div>
      </div>
      <hr style="border-color:var(--border);margin:14px 0"/>
      <div class="row">
        <div class="col"><label>Batch Apply Platform<select id="applyPlat"><option value="">All Direct (Naukri + LinkedIn + Instahyre)</option><option value="linkedin">LinkedIn Easy Apply</option><option value="naukri">Naukri Direct</option><option value="instahyre">Instahyre</option><option value="indeed">Indeed</option></select></label></div>
        <div class="col"><label>Apply Mode<select id="applyMode"><option value="auto" selected>Auto Submit (Direct)</option><option value="review">Review (Screenshots)</option></select></label></div>
        <div class="col"><label>Limit<input type="number" id="applyLimit" value="5" min="1" max="50"/></label></div>
        <div class="col" style="padding-top:12px"><button class="warn" onclick="batchApply()">🤖 Run Auto-Apply</button></div>
      </div>
    </div>

    <div class="card">
      <div class="row" style="margin-bottom:10px;justify-content:space-between">
        <div class="row" style="gap:10px">
          <input id="jobFilter" placeholder="Filter by company, role, location, or source..." oninput="renderJobs()" style="width:320px"/>
          <label style="display:flex;align-items:center;gap:6px;width:auto;margin:0"><input type="checkbox" id="onlyUnapplied" onchange="renderJobs()" style="width:auto"/> Unapplied only</label>
        </div>
        <span class="badge info" id="jobsCountBadge">0 jobs</span>
      </div>
      <div class="table-wrap"><table><thead><tr><th>Scraped</th><th>Posted</th><th>Company</th><th>Role</th><th>Platform</th><th>Location</th><th>Fit</th><th>Tailored Resume</th><th>Status</th><th>Actions</th></tr></thead><tbody id="jobsBody"></tbody></table></div>
    </div>
  </div>

  <!-- CONTACTS & OUTREACH PERSONS -->
  <div id="tab-contacts" class="tab">
    <h1>👥 Target-Company Contacts &amp; Outreach Persons</h1>
    <div class="card">
      <div class="row">
        <div class="col"><label>Target Company (blank = companies from extracted jobs)<input id="ctCompany" placeholder="e.g. BlackRock or leave blank"/></label></div>
        <div class="col"><label>Max Companies<input type="number" id="ctMax" value="8" min="1" max="30"/></label></div>
        <div class="col" style="padding-top:12px">
          <label style="display:flex;align-items:center;gap:6px;margin-bottom:8px"><input type="checkbox" id="ctAutoConnect" checked style="width:auto"/> Send LinkedIn Connect Requests (HR &amp; Employees)</label>
          <button onclick="extractContacts()">🔍 Extract Contacts &amp; Send LinkedIn Connects</button>
          <button class="sec" onclick="extractCsvContacts()">📄 Load CSV Emails</button>
          <button class="sec" onclick="generateLeads()">🔗 Generate Leads URLs</button>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="row" style="margin-bottom:10px">
        <input id="ctFilter" placeholder="Filter by company, name, category, email, phone, status..." oninput="renderContacts()" style="max-width:340px"/>
        <select id="ctCatFilter" onchange="renderContacts()" style="max-width:170px">
          <option value="">All Categories</option><option value="HR">HR</option><option value="Hiring Manager">Hiring Manager</option><option value="Employee">Employee</option><option value="Company Contact">Company Contact</option>
        </select>
        <select id="ctStatusFilter" onchange="renderContacts()" style="max-width:190px">
          <option value="">All Statuses</option>
          <option value="__outreach__">Outreach Persons Only</option>
          <option value="Extracted">Extracted</option>
          <option value="Email Sent">Email Sent</option>
          <option value="Connection Previewed">Connection Previewed</option>
          <option value="Connection Sent">Connection Sent</option>
          <option value="Message Sent">Message Sent</option>
        </select>
        <span class="badge info" id="ctCountBadge">0 contacts</span>
      </div>
      <div class="table-wrap"><table><thead><tr><th>Date</th><th>Company</th><th>Name</th><th>Category</th><th>Title</th><th>Email</th><th>Phone</th><th>LinkedIn</th><th>Status</th><th>Last Action</th><th>Outreach</th></tr></thead><tbody id="ctBody"></tbody></table></div>
    </div>
    <div class="card">
      <h3>🔗 Generated Leads Search URLs (<span id="leadsCount">0</span>)</h3>
      <div class="table-wrap"><table><thead><tr><th>Company</th><th>Category</th><th>Role</th><th>Location</th><th>LinkedIn Search</th><th>Careers</th></tr></thead><tbody id="leadsBody"></tbody></table></div>
    </div>
  </div>

  <!-- EMAIL OUTREACH & SENT MAILS -->
  <div id="tab-email" class="tab">
    <h1>📧 Email Outreach &amp; Mails Sent for Reaching Out</h1>
    <div class="card">
      <div class="row">
        <div class="col"><label>Template<select id="emTmpl"><option value="auto">Auto by Contact Role (HR / Manager / Referral)</option><option value="hr">HR Application</option><option value="referral">Employee Referral</option><option value="hiring_manager">Hiring Manager Pitch</option><option value="followup">Follow-up</option></select></label></div>
        <div class="col"><label>Company Filter (optional)<input id="emCompany" placeholder="Leave blank for all"/></label></div>
        <div class="col"><label>Max Emails<input type="number" id="emLimit" value="10" min="1" max="50"/></label></div>
        <div class="col" style="padding-top:10px">
          <label style="display:flex;align-items:center;gap:6px"><input type="checkbox" id="emDry" style="width:auto"/> Dry Run (Preview Only)</label>
          <button class="ok" onclick="sendBatchEmail()">📬 Run Batch Email Outreach</button>
          <button class="sec" onclick="sendReportNow()">📨 Email Update Report</button>
        </div>
      </div>
    </div>

    <div class="card">
      <h3>📨 Mails Sent for Reaching Out (<span id="sentMailsCount">0</span>)</h3>
      <div class="table-wrap"><table><thead><tr><th>Date</th><th>Company</th><th>Outreach Person</th><th>Recipient Email</th><th>Subject / Details</th><th>Mail Content</th></tr></thead><tbody id="sentMailsBody"></tbody></table></div>
    </div>

    <div class="card">
      <h3>👁 Email Template Preview / Sent Message Inspector</h3>
      <div class="row">
        <div class="col"><label>Contact Name<input id="pvName" value="Priya Sharma"/></label></div>
        <div class="col"><label>Company<input id="pvCompany" value="BlackRock"/></label></div>
        <div class="col"><label>Role<input id="pvRole" value="Python Developer"/></label></div>
        <div class="col" style="padding-top:12px"><button class="sec" onclick="previewEmail()">👁 Preview Template</button></div>
      </div>
      <div class="logs" id="emPreviewBox" style="margin-top:10px">Click Preview Template or View on any sent mail...</div>
    </div>
  </div>

  <!-- LINKEDIN AUTOMATION -->
  <div id="tab-linkedin" class="tab">
    <h1>🔗 LinkedIn Connection &amp; Message Automation</h1>
    <div class="card">
      <div class="row">
        <div class="col"><label>Mode<select id="liMode"><option value="review">Review (Screenshots)</option><option value="auto">Auto (Send Live)</option></select></label></div>
        <div class="col"><label>Action<select id="liAction"><option value="all">Auto (Connect or Message)</option><option value="connect">Connect Only</option><option value="message">Message 1st-Degree Only</option></select></label></div>
        <div class="col"><label>Category<select id="liCat"><option value="all">All (HR + Employees)</option><option value="hr">HR / Hiring Managers</option><option value="employee">Employees</option></select></label></div>
        <div class="col"><label>Company Filter<input id="liCompany" placeholder="Optional"/></label></div>
        <div class="col"><label>Limit<input type="number" id="liLimit" value="5" min="1" max="30"/></label></div>
      </div>
      <button class="ok" onclick="runLinkedInOutreach()" style="margin-top:8px">▶ Run LinkedIn Automation</button>
    </div>
    <div class="card">
      <h3>📸 Recent Application &amp; Outreach Screenshots</h3>
      <div class="shots" id="shotsGrid"></div>
    </div>
  </div>

  <!-- SETTINGS, SAFETY & AUTH -->
  <div id="tab-settings" class="tab">
    <h1>⚙️ Profile, Safer Rate Limits, Auth &amp; Templates</h1>
    <div class="row">
      <div class="card col">
        <h3>📄 Upload Base Resume &amp; Auto-Configure</h3>
        <input type="file" id="resumeFile" accept=".pdf,.docx,.txt"/>
        <button onclick="uploadResume()" style="margin-top:10px">Upload &amp; Parse Resume</button>
        <div id="resumeInfo" style="margin-top:10px;font-size:13px;color:var(--muted)"></div>
      </div>
      <div class="card col">
        <h3>🔐 Platform Authentication</h3>
        <div id="authDetails"></div>
        <div class="row" style="margin-top:10px">
          <button class="sec" onclick="launchAuth('linkedin')">Login LinkedIn</button>
          <button class="sec" onclick="launchAuth('naukri')">Login Naukri</button>
          <button class="sec" onclick="launchAuth('instahyre')">Login Instahyre</button>
          <button class="sec" onclick="launchAuth('indeed')">Login Indeed</button>
        </div>
      </div>
    </div>

    <div class="card">
      <h3>🛡️ Safer Scraper &amp; Anti-Block Rate Limits</h3>
      <div class="row">
        <div class="col"><label>Min Delay (sec)<input type="number" step="0.5" id="sfMinDelay"/></label></div>
        <div class="col"><label>Max Delay (sec)<input type="number" step="0.5" id="sfMaxDelay"/></label></div>
        <div class="col"><label>Max Jobs / Platform Cap<input type="number" id="sfMaxJobs"/></label></div>
        <div class="col"><label>Max Requests / Platform<input type="number" id="sfMaxReqs"/></label></div>
        <div class="col"><label>Max Companies Crawl / Run<input type="number" id="sfMaxCos"/></label></div>
      </div>
    </div>

    <div class="card">
      <h3>📝 Edit Candidate Profile &amp; Outreach Templates</h3>
      <div class="row">
        <div class="col"><label>Full Name<input id="stName"/></label></div>
        <div class="col"><label>Email<input id="stEmail"/></label></div>
        <div class="col"><label>Phone<input id="stPhone"/></label></div>
        <div class="col"><label>Current Role<input id="stRole"/></label></div>
      </div>
      <div class="row">
        <div class="col"><label>Target Locations (comma-separated)<input id="stLocs"/></label></div>
        <div class="col"><label>Skills (comma-separated)<input id="stSkills"/></label></div>
        <div class="col"><label>LinkedIn URL<input id="stLinkedIn"/></label></div>
      </div>
      <div class="row">
        <div class="col"><label>HR Connect Note (&lt;=280 chars)<textarea id="tplHrConn" rows="3"></textarea></label></div>
        <div class="col"><label>Employee Connect Note (&lt;=280 chars)<textarea id="tplEmpConn" rows="3"></textarea></label></div>
      </div>
      <div class="row">
        <div class="col"><label>HR LinkedIn Message<textarea id="tplHrMsg" rows="4"></textarea></label></div>
        <div class="col"><label>Employee LinkedIn Message<textarea id="tplEmpMsg" rows="4"></textarea></label></div>
      </div>
      <button class="ok" onclick="saveSettings()">💾 Save Profile, Safety Limits &amp; Templates</button>
    </div>
  </div>
</div>

<script>
let ALL_JOBS = [], ALL_CONTACTS = [], ALL_LEADS = [], ALL_EMAILS_SENT = [], CUR_SETTINGS = {};

function showTab(id, btn){
  document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b=>b.classList.remove('active'));
  document.getElementById('tab-'+id).classList.add('active');
  if(btn) btn.classList.add('active');
}

async function api(path, method='GET', body=null){
  const opts = {method, headers:{'Content-Type':'application/json'}};
  if(body!==null) opts.body = JSON.stringify(body);
  const r = await fetch(path, opts);
  return await r.json();
}

function esc(s){return (s??'').toString().replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}

async function refreshOverview(){
  const d = await api('/api/overview');
  const s = d.stats || {}, ba = s.by_action || {};
  const kpis = [
    ['Jobs Extracted', s.jobs_scraped||0],
    ['Tailored Resumes', d.tailored_resumes||0],
    ['Applied', s.jobs_applied||0],
    ['Contacts Found', s.total_contacts||0],
    ['Emails Found', s.contacts_with_email||0],
    ['Outreach Persons', d.outreach_persons||0],
    ['Emails Sent', ba['Email Sent']||0],
    ['LinkedIn Sent', (ba['Connection Sent']||0)+(ba['DM Sent']||0)],
    ['Replies', ba['Reply Received']||0],
    ['Leads URLs', s.total_leads||0]
  ];
  document.getElementById('kpiGrid').innerHTML = kpis.map(([l,v])=>`<div class="kpi"><div class="lbl">${l}</div><div class="val">${v}</div></div>`).join('');
  document.getElementById('actBody').innerHTML = (d.activities||[]).map(a=>`<tr><td>${esc(a.date)}</td><td><b>${esc(a.company)}</b></td><td>${esc(a.contact)}</td><td><span class="badge info">${esc(a.action)}</span></td><td>${esc(a.notes)}</td></tr>`).join('') || '<tr><td colspan="5">No activity yet.</td></tr>';
  document.getElementById('fuBody').innerHTML = (d.followups||[]).map(f=>`<tr><td><b>${esc(f.company)}</b></td><td>${esc(f.contact)}</td><td>${esc(f.dm_date)}</td></tr>`).join('') || '<tr><td colspan="3">No follow-ups due.</td></tr>';

  const auth = d.auth || {};
  document.getElementById('authMini').innerHTML = Object.entries(auth).map(([k,v])=>`${v.authenticated?'🟢':'🔴'} ${esc(v.name)}`).join('<br/>');
  document.getElementById('authDetails').innerHTML = Object.entries(auth).map(([k,v])=>`<span class="badge ${v.authenticated?'ok':'warn'}" style="margin-right:6px">${esc(v.name)}: ${v.authenticated?'Ready':'Needs Login'}</span>`).join('');
  document.getElementById('resumeInfo').innerHTML = d.resume ? `Active base resume: <b>${esc(d.resume)}</b>` : 'No resume uploaded yet.';
}

async function refreshJobs(){
  const d = await api('/api/jobs');
  ALL_JOBS = d.jobs || [];
  renderJobs();
}

function renderJobs(){
  const q = (document.getElementById('jobFilter').value||'').toLowerCase();
  const unapp = document.getElementById('onlyUnapplied').checked;
  const rows = ALL_JOBS.filter(j=>{
    if(unapp && (j.applied || j.status==='Applied')) return false;
    if(q && !(`${j.company} ${j.title} ${j.source} ${j.location}`.toLowerCase().includes(q))) return false;
    return true;
  });
  document.getElementById('jobsCountBadge').textContent = `${rows.length} / ${ALL_JOBS.length} jobs`;
  document.getElementById('jobsBody').innerHTML = rows.map(j=>{
    const tr = j.tailored_resume_path ? j.tailored_resume_path.split(/[\\/]/).pop() : '';
    const trHtml = tr
      ? `<a href="/resumes/${encodeURIComponent(tr)}" target="_blank">📄 PDF</a>`
      : `<button class="sec sm" onclick="tailorOne('${esc(j.url)}')">Tailor</button>`;
    return `<tr>
      <td>${esc(j.scraped_on)}</td>
      <td>${esc(j.posted_date||'-')}</td>
      <td><b>${esc(j.company)}</b></td>
      <td><a href="${esc(j.url)}" target="_blank">${esc(j.title)}</a></td>
      <td><span class="badge">${esc(j.source)}</span></td>
      <td>${esc(j.location)}</td>
      <td>${j.fitness_score?j.fitness_score+'%':'-'}</td>
      <td>${trHtml}</td>
      <td><span class="badge ${j.applied||j.status==='Applied'?'ok':'warn'}">${esc(j.status||(j.applied?'Applied':'Ready to Apply'))}</span></td>
      <td style="white-space:nowrap">
        <button class="sec sm" onclick="applyOne('${esc(j.url)}','review')">Preview</button>
        <button class="ok sm" onclick="markApplied('${esc(j.url)}')">✓ Applied</button>
      </td>
    </tr>`;
  }).join('') || '<tr><td colspan="10">No jobs match.</td></tr>';
}

async function refreshContacts(){
  const d = await api('/api/contacts');
  ALL_CONTACTS = d.contacts || [];
  ALL_LEADS = d.leads || [];
  renderContacts();
  document.getElementById('leadsCount').textContent = ALL_LEADS.length;
  document.getElementById('leadsBody').innerHTML = ALL_LEADS.map(l=>`<tr>
    <td><b>${esc(l.company)}</b></td><td>${esc(l.category)}</td><td>${esc(l.role)}</td><td>${esc(l.location)}</td>
    <td><a href="${esc(l.search_url)}" target="_blank">Search ↗</a></td>
    <td>${l.careers_url?`<a href="${esc(l.careers_url)}" target="_blank">Careers ↗</a>`:'-'}</td>
  </tr>`).join('') || '<tr><td colspan="6">No leads generated yet.</td></tr>';
}

function renderContacts(){
  const q = (document.getElementById('ctFilter').value||'').toLowerCase();
  const cat = document.getElementById('ctCatFilter').value;
  const st = document.getElementById('ctStatusFilter').value;
  const rows = ALL_CONTACTS.filter(c=>{
    if(cat && (c.category||'') !== cat) return false;
    if(st === '__outreach__' && !(c.email_sent || c.dm_sent || (c.outreach_status && c.outreach_status !== 'Extracted'))) return false;
    if(st && st !== '__outreach__' && (c.outreach_status||'Extracted') !== st) return false;
    if(q && !(`${c.company} ${c.name} ${c.category} ${c.position} ${c.email} ${c.phone} ${c.outreach_status}`.toLowerCase().includes(q))) return false;
    return true;
  });
  document.getElementById('ctCountBadge').textContent = `${rows.length} / ${ALL_CONTACTS.length} contacts`;
  document.getElementById('ctBody').innerHTML = rows.map(c=>{
    const statusCls = (c.email_sent || c.outreach_status==='Connection Sent' || c.outreach_status==='Message Sent') ? 'ok' : ((c.outreach_status||'Extracted')==='Extracted' ? '' : 'info');
    const actionBtn = c.email
      ? `<button class="ok sm" onclick="sendSingleEmail(${c.id})">✉ Mail</button>`
      : '-';
    return `<tr>
      <td>${esc(c.found_on)}</td>
      <td><b>${esc(c.company)}</b></td><td>${esc(c.name)}</td>
      <td><span class="badge info">${esc(c.category||'Employee')}</span></td>
      <td>${esc(c.position)}</td>
      <td>${c.email?`<a href="mailto:${esc(c.email)}">${esc(c.email)}</a>`:'-'}</td>
      <td>${esc(c.phone)||'-'}</td>
      <td>${c.linkedin_url?`<a href="${esc(c.linkedin_url)}" target="_blank">Profile ↗</a>`:'-'}</td>
      <td><span class="badge ${statusCls}">${esc(c.outreach_status||'Extracted')}</span></td>
      <td>${esc(c.last_action_date||'-')}</td>
      <td>${actionBtn}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="11">No contacts yet. Click Extract above.</td></tr>';
}

async function refreshOutreach(){
  const d = await api('/api/outreach');
  ALL_EMAILS_SENT = d.emails_sent || [];
  const persons = d.outreach_persons || [];
  const msgByEmail = {};
  persons.forEach(p=>{ if(p.email && p.message_used) msgByEmail[p.email.toLowerCase()] = p.message_used; });
  document.getElementById('sentMailsCount').textContent = ALL_EMAILS_SENT.length;
  document.getElementById('sentMailsBody').innerHTML = ALL_EMAILS_SENT.map((m, idx)=>`<tr>
    <td>${esc(m.date)}</td>
    <td><b>${esc(m.company)}</b></td>
    <td>${esc(m.contact)}</td>
    <td>${esc(m.email)}</td>
    <td>${esc(m.notes)}</td>
    <td><button class="sec sm" onclick="inspectSentMail(${idx})">👁 View</button></td>
  </tr>`).join('') || '<tr><td colspan="6">No outreach emails sent yet.</td></tr>';
  window._MSG_BY_EMAIL = msgByEmail;
}

function inspectSentMail(idx){
  const m = ALL_EMAILS_SENT[idx];
  if(!m) return;
  const full = (window._MSG_BY_EMAIL||{})[(m.email||'').toLowerCase()] || m.notes || '';
  document.getElementById('emPreviewBox').textContent = `To: ${m.contact} <${m.email}>\nCompany: ${m.company}\nDate: ${m.date}\n\n${full}`;
}

async function refreshScreenshots(){
  const d = await api('/api/screenshots');
  document.getElementById('shotsGrid').innerHTML = (d.files||[]).map(f=>`<div><div style="font-size:11px;color:var(--muted);margin-bottom:4px">${esc(f)}</div><img src="/screenshots/${encodeURI(f)}"/></div>`).join('') || '<div style="color:var(--muted)">No screenshots yet.</div>';
}

async function loadSettings(){
  const d = await api('/api/settings');
  CUR_SETTINGS = d;
  const p = d.profile||{}, t = (d.config?.linkedin_outreach?.templates)||{}, sf = (d.config?.safety)||{};
  document.getElementById('stName').value = p.name||'';
  document.getElementById('stEmail').value = p.email||'';
  document.getElementById('stPhone').value = p.phone||'';
  document.getElementById('stRole').value = p.current_role||'';
  document.getElementById('stLocs').value = (p.target_locations||[]).join(', ');
  document.getElementById('stSkills').value = (p.skills||[]).join(', ');
  document.getElementById('stLinkedIn').value = p.linkedin_url||'';
  document.getElementById('tplHrConn').value = t.hr_connect_note||'';
  document.getElementById('tplEmpConn').value = t.employee_connect_note||'';
  document.getElementById('tplHrMsg').value = t.hr_message_template||'';
  document.getElementById('tplEmpMsg').value = t.employee_message_template||'';
  document.getElementById('sfMinDelay').value = sf.min_delay_sec ?? 2.0;
  document.getElementById('sfMaxDelay').value = sf.max_delay_sec ?? 4.5;
  document.getElementById('sfMaxJobs').value = sf.max_jobs_per_platform_cap ?? 8;
  document.getElementById('sfMaxReqs').value = sf.max_requests_per_platform_run ?? 18;
  document.getElementById('sfMaxCos').value = sf.max_companies_crawl_per_run ?? 8;
}

async function saveSettings(){
  const p = CUR_SETTINGS.profile || {}, cfg = CUR_SETTINGS.config || {};
  p.name = document.getElementById('stName').value.trim();
  p.email = document.getElementById('stEmail').value.trim();
  p.phone = document.getElementById('stPhone').value.trim();
  p.current_role = document.getElementById('stRole').value.trim();
  p.target_locations = document.getElementById('stLocs').value.split(',').map(s=>s.trim()).filter(Boolean);
  p.skills = document.getElementById('stSkills').value.split(',').map(s=>s.trim()).filter(Boolean);
  p.linkedin_url = document.getElementById('stLinkedIn').value.trim();
  cfg.safety = cfg.safety || {};
  cfg.safety.min_delay_sec = parseFloat(document.getElementById('sfMinDelay').value||'2.0');
  cfg.safety.max_delay_sec = parseFloat(document.getElementById('sfMaxDelay').value||'4.5');
  cfg.safety.max_jobs_per_platform_cap = parseInt(document.getElementById('sfMaxJobs').value||'8',10);
  cfg.safety.max_requests_per_platform_run = parseInt(document.getElementById('sfMaxReqs').value||'18',10);
  cfg.safety.max_companies_crawl_per_run = parseInt(document.getElementById('sfMaxCos').value||'8',10);
  cfg.linkedin_outreach = cfg.linkedin_outreach || {};
  cfg.linkedin_outreach.templates = {
    hr_connect_note: document.getElementById('tplHrConn').value,
    employee_connect_note: document.getElementById('tplEmpConn').value,
    hr_message_template: document.getElementById('tplHrMsg').value,
    employee_message_template: document.getElementById('tplEmpMsg').value
  };
  await api('/api/settings','POST',{profile:p, config:cfg});
  alert('Settings saved!');
  refreshAll();
}

async function uploadResume(){
  const inp = document.getElementById('resumeFile');
  if(!inp.files.length) return alert('Select a resume file first.');
  const file = inp.files[0];
  const b64 = await new Promise((res,rej)=>{const fr=new FileReader();fr.onload=()=>res(fr.result.split(',')[1]);fr.onerror=rej;fr.readAsDataURL(file);});
  const r = await api('/api/resume/upload','POST',{filename:file.name, content_b64:b64});
  alert(r.message||'Uploaded & parsed!');
  await loadSettings();
  refreshOverview();
}

async function pollTask(){
  const t = await api('/api/task');
  const bar = document.getElementById('taskBar');
  if(t.running || t.logs){
    bar.style.display = 'block';
    document.getElementById('taskTitle').textContent = t.name || 'Task';
    const b = document.getElementById('taskBadge');
    b.textContent = t.running ? 'RUNNING' : (t.error ? 'ERROR' : 'DONE');
    b.className = 'badge ' + (t.running ? 'info' : (t.error ? 'warn' : 'ok'));
    const box = document.getElementById('taskLogs');
    box.textContent = t.logs || '';
    box.scrollTop = box.scrollHeight;
  }
  if(t.running) setTimeout(pollTask, 1500);
  else refreshAll();
}

async function trigger(path, body={}){
  const r = await api(path,'POST',body);
  if(r.error) alert(r.error);
  pollTask();
}

function runPipeline(){
  trigger('/api/pipeline/run',{
    track: document.getElementById('pipeTrack').value,
    mode: document.getElementById('pipeMode').value,
    outreach_mode: document.getElementById('pipeOutreachMode').value,
    tailor_resumes: document.getElementById('pipeTailor').checked,
    email_outreach: document.getElementById('pipeEmail').checked,
    linkedin_outreach: document.getElementById('pipeLI').checked,
    send_report: document.getElementById('pipeReport').checked
  });
}
function scrapeJobs(){
  const plats = document.getElementById('jobPlatforms').value.split(',').map(s=>s.trim()).filter(Boolean);
  trigger('/api/jobs/scrape',{track:document.getElementById('jobTrack').value, platforms:plats, deep:false});
}
function scrapeDeep(){ trigger('/api/jobs/scrape',{deep:true}); }
function tailorAllResumes(){ trigger('/api/resumes/customize',{limit:25}); }
function tailorOne(url){ trigger('/api/resumes/customize',{url}); }
async function purgeOldJobs(){
  if(!confirm('Remove jobs older than 7 days from hunter.db?')) return;
  await api('/api/jobs/cleanup','POST',{days:7});
  refreshAll();
}
function batchApply(){
  trigger('/api/jobs/apply',{
    platform: document.getElementById('applyPlat').value||null,
    mode: document.getElementById('applyMode').value,
    limit: parseInt(document.getElementById('applyLimit').value||'5',10)
  });
}
function applyOne(url, mode){ trigger('/api/jobs/apply',{url, mode}); }
async function markApplied(url){ await api('/api/jobs/status','POST',{url, status:'Applied'}); refreshAll(); }
function extractContacts(){
  trigger('/api/contacts/extract',{
    company: document.getElementById('ctCompany').value.trim()||null,
    max_companies: parseInt(document.getElementById('ctMax').value||'8',10),
    auto_connect: document.getElementById('ctAutoConnect').checked,
    connect_mode: 'auto'
  });
}
function extractCsvContacts(){ trigger('/api/contacts/extract',{csv_only:true}); }
function generateLeads(){ trigger('/api/leads/generate',{scraped_only:true}); }
function sendBatchEmail(){
  trigger('/api/outreach/email',{
    template: document.getElementById('emTmpl').value,
    company: document.getElementById('emCompany').value.trim()||null,
    limit: parseInt(document.getElementById('emLimit').value||'10',10),
    dry_run: document.getElementById('emDry').checked
  });
}
async function sendSingleEmail(contactId){
  if(!confirm('Send live outreach email with tailored resume to this contact?')) return;
  trigger('/api/outreach/email',{contact_id: contactId, template:'auto', dry_run:false});
}
async function previewEmail(){
  const r = await api('/api/outreach/email','POST',{
    preview_only:true,
    name: document.getElementById('pvName').value,
    company: document.getElementById('pvCompany').value,
    job_role: document.getElementById('pvRole').value,
    template: document.getElementById('emTmpl').value
  });
  document.getElementById('emPreviewBox').textContent = `Subject: ${r.subject}\n\n${r.body}`;
}
function sendReportNow(){ trigger('/api/report/send',{}); }
function runLinkedInOutreach(){
  trigger('/api/outreach/linkedin',{
    mode: document.getElementById('liMode').value,
    action: document.getElementById('liAction').value,
    category: document.getElementById('liCat').value,
    company: document.getElementById('liCompany').value.trim()||null,
    limit: parseInt(document.getElementById('liLimit').value||'5',10)
  });
}
function checkOutcomes(){ trigger('/api/outreach/check',{}); }
function launchAuth(plat){ trigger('/api/auth/login',{platform:plat}); }
async function refreshSchedule(){
  const d = await api('/api/schedule');
  const tasks = d.tasks || [];
  document.getElementById('schedStatus').innerHTML = tasks.length
    ? tasks.map(t=>`<span class="badge ok" style="margin-right:8px">🟢 ${esc(t.name)} | State: ${esc(t.state)} | Next: ${esc(t.next_run)}</span>`).join('')
    : '<span class="badge warn">Not scheduled yet</span>';
}
async function installSchedule(){
  await api('/api/schedule','POST',{action:'install'});
  await refreshSchedule();
}
async function removeSchedule(){
  await api('/api/schedule','POST',{action:'remove'});
  await refreshSchedule();
}

function refreshAll(){ refreshOverview(); refreshJobs(); refreshContacts(); refreshOutreach(); refreshScreenshots(); refreshSchedule(); }
refreshAll(); loadSettings();
</script>
</body>
</html>
"""


class HunterHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send_json(self, data: dict, status: int = 200):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/overview":
            res = find_resume_file(load_profile(exit_on_missing=False))
            jobs = get_jobs(unapplied_only=False)
            tailored_count = sum(1 for j in jobs if (j.get("tailored_resume_path") or "").strip())
            self._send_json({
                "stats": get_stats(),
                "tailored_resumes": tailored_count,
                "outreach_persons": len(get_outreach_persons()),
                "activities": recent_activity(25),
                "followups": get_followups(),
                "auth": get_auth_status(),
                "resume": res.name if res else "",
            })
            return

        if path == "/api/jobs":
            self._send_json({"jobs": get_jobs(unapplied_only=False)})
            return

        if path == "/api/contacts":
            self._send_json({"contacts": get_contacts(), "leads": get_leads()})
            return

        if path == "/api/outreach":
            self._send_json({
                "outreach_persons": get_outreach_persons(),
                "emails_sent": get_emails_sent(200),
            })
            return

        if path == "/api/screenshots":
            self._send_json({"files": _list_screenshots()})
            return

        if path.startswith("/screenshots/"):
            rel = urllib.parse.unquote(path[len("/screenshots/"):]).lstrip("/")
            target = (APPLICATIONS_DIR / rel).resolve()
            if APPLICATIONS_DIR.resolve() in target.parents and target.is_file():
                data = target.read_bytes()
                ctype = mimetypes.guess_type(str(target))[0] or "image/png"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_error(404)
            return

        if path.startswith("/resumes/"):
            rel = urllib.parse.unquote(path[len("/resumes/"):]).lstrip("/")
            target = (TAILORED_RESUMES_DIR / rel).resolve()
            if TAILORED_RESUMES_DIR.resolve() in target.parents and target.is_file():
                data = target.read_bytes()
                ctype = mimetypes.guess_type(str(target))[0] or "application/pdf"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_error(404)
            return

        if path == "/api/settings":
            self._send_json({
                "profile": load_profile(exit_on_missing=False),
                "config": load_pipeline_config(),
            })
            return

        if path == "/api/task":
            with _TASK_LOCK:
                self._send_json(dict(_TASK_STATE))
            return

        if path == "/api/schedule":
            from scheduler import get_schedule_status
            self._send_json({"tasks": get_schedule_status()})
            return

        self.send_error(404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self._read_json()

        if path == "/api/pipeline/run":
            from pipeline import run_master_pipeline
            ok = _start_background_task(
                "Master Automated Pipeline",
                run_master_pipeline,
                track=body.get("track"),
                apply_mode=body.get("mode"),
                do_tailor_resumes=body.get("tailor_resumes"),
                do_email_outreach=body.get("email_outreach"),
                do_linkedin_outreach=body.get("linkedin_outreach"),
                outreach_mode=body.get("outreach_mode"),
                send_report=body.get("send_report"),
            )
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/jobs/scrape":
            if body.get("deep"):
                from obscura_scraper import run_all as deep_run
                ok = _start_background_task("Deep Career & Indeed Scraper", deep_run)
            else:
                from jobs import run_all_scrapers
                ok = _start_background_task(
                    "Multi-Platform Job Scraper (Safe Limits)",
                    run_all_scrapers,
                    track=body.get("track"),
                    platforms=body.get("platforms") or None,
                )
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/jobs/cleanup":
            res = delete_old_jobs(older_than_days=int(body.get("days", 7)), include_all_tables=bool(body.get("all_tables", False)))
            self._send_json({"ok": True, "deleted": res})
            return

        if path == "/api/resumes/customize":
            from resume_customizer import customize_resume_for_job, customize_resumes_for_jobs
            if body.get("url"):
                job = next((j for j in get_jobs(unapplied_only=False) if j.get("url") == body["url"]), None)
                if not job:
                    self._send_json({"started": False, "error": "Job not found."}, status=404)
                    return
                ok = _start_background_task("Tailor Resume for Job", customize_resume_for_job, job)
            else:
                ok = _start_background_task(
                    "Batch JD Resume Customizer",
                    customize_resumes_for_jobs,
                    limit=int(body.get("limit", 25)),
                    force=bool(body.get("force", False)),
                    unapplied_only=False,
                )
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/jobs/apply":
            from apply import batch_apply, run_single_url
            if body.get("url"):
                ok = _start_background_task("Single Job Auto-Apply", run_single_url, body["url"], mode=body.get("mode", "review"))
            else:
                ok = _start_background_task(
                    "Batch Auto-Apply",
                    batch_apply,
                    source_filter=body.get("platform"),
                    limit=int(body.get("limit", 5)),
                    confirm=(body.get("mode") == "auto"),
                )
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/jobs/status":
            if body.get("url"):
                update_job_status(body["url"], status=body.get("status", "Applied"))
                log(body.get("company", "Job"), body.get("status", "Applied"), "", "Updated via Dashboard", body["url"])
            self._send_json({"ok": True})
            return

        if path == "/api/contacts/extract":
            from contacts import extract_and_connect_outreach, load_csv_contacts
            if body.get("csv_only"):
                ok = _start_background_task("Load CSV Contacts", load_csv_contacts)
            else:
                ok = _start_background_task(
                    "HR & Employee Contact Extraction + LinkedIn Connect",
                    extract_and_connect_outreach,
                    target_company=body.get("company"),
                    max_companies=int(body.get("max_companies", 8)),
                    connect_linkedin=body.get("auto_connect", True),
                    connect_mode=body.get("connect_mode", "auto"),
                )
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/leads/generate":
            from leads import run as leads_run
            ok = _start_background_task(
                "Generate Target-Company LinkedIn Leads URLs",
                leads_run,
                include_scraped_jobs=True,
                scraped_only=bool(body.get("scraped_only", False)),
            )
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/outreach/email":
            from outreach import batch_send, preview_email, send_to_contact_id
            if body.get("preview_only"):
                subj, txt = preview_email(body.get("name", "Hiring Team"), body.get("company", "Company"), body.get("template", "hr"), body.get("job_role", ""))
                self._send_json({"subject": subj, "body": txt})
                return
            if body.get("contact_id"):
                ok = _start_background_task(
                    f"Single Contact Email (#{body['contact_id']})",
                    send_to_contact_id,
                    int(body["contact_id"]),
                    template=body.get("template", "auto"),
                    dry_run=bool(body.get("dry_run", False)),
                )
                self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
                return
            ok = _start_background_task(
                "Batch Email Outreach",
                batch_send,
                template=body.get("template", "auto"),
                dry_run=bool(body.get("dry_run", True)),
                company_filter=body.get("company"),
                limit=int(body.get("limit", 10)),
            )
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/report/send":
            from pipeline import dispatch_report, generate_report
            def _send_rep():
                prof = load_profile(exit_on_missing=False)
                cfg = load_pipeline_config()
                track = cfg.get("pipeline", {}).get("default_track", "all")
                txt, htm = generate_report(prof, cfg, track, {})
                sent = dispatch_report(cfg, txt, htm, track)
                print(f"[report] Email report sent={sent}")
                return {"sent": sent}
            ok = _start_background_task("Send Pipeline Update Email", _send_rep)
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/outreach/linkedin":
            from linkedin_outreach import run_outreach
            ok = _start_background_task(
                "LinkedIn Connection & Message Outreach",
                run_outreach,
                mode=body.get("mode", "review"),
                action=body.get("action", "all"),
                category=body.get("category", "all"),
                company=body.get("company"),
                limit=int(body.get("limit", 5)),
            )
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/outreach/check":
            from check_gmail import check_gmail_outcomes
            ok = _start_background_task("Scan Gmail & Instahyre Outcomes", check_gmail_outcomes)
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/settings":
            if isinstance(body.get("profile"), dict):
                save_profile(body["profile"])
            if isinstance(body.get("config"), dict):
                save_pipeline_config(body["config"])
            self._send_json({"ok": True})
            return

        if path == "/api/resume/upload":
            fname = os.path.basename(body.get("filename") or "resume.pdf")
            content_b64 = body.get("content_b64") or ""
            RESOURCE_DIR.mkdir(parents=True, exist_ok=True)
            dest = RESOURCE_DIR / fname
            dest.write_bytes(base64.b64decode(content_b64))
            from setup_resume import run_setup
            res = run_setup(file_path=str(dest), interactive=False)
            self._send_json({"ok": res is not None, "message": f"Parsed {fname} and updated profile!" if res else "Saved file, but parsing failed."})
            return

        if path == "/api/auth/login":
            plat = body.get("platform", "linkedin")
            from setup_auth import authenticate_platform
            ok = _start_background_task(f"Browser Auth: {plat}", authenticate_platform, plat)
            self._send_json({"started": ok, "error": "" if ok else "Another task is already running."})
            return

        if path == "/api/schedule":
            from scheduler import get_schedule_status, install_daily_tasks, remove_daily_tasks
            act = body.get("action", "status")
            if act == "install":
                res = install_daily_tasks()
                self._send_json({"ok": all(r.get("installed") for r in res), "results": res, "tasks": get_schedule_status()})
            elif act == "remove":
                cnt = remove_daily_tasks()
                self._send_json({"ok": True, "removed": cnt, "tasks": get_schedule_status()})
            else:
                self._send_json({"ok": True, "tasks": get_schedule_status()})
            return

        self.send_error(404)


def run_server(host: str = "127.0.0.1", port: int = 8501, open_browser: bool = False):
    server = ThreadingHTTPServer((host, port), HunterHandler)
    url = f"http://{host}:{port}"
    print(f"[+] Hunter Master Web UI running at {url}")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Launch Hunter Master Web Dashboard.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--open", action="store_true", help="Open dashboard in browser automatically")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, open_browser=args.open)
