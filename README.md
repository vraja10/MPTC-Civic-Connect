# MPTC Civic Connect (MPD Municipal Issue Portal)

A web application built with **Flask** and **SQLite** for collecting ward-level and road-level civic problems under the MPD / Municipality standard, routing them directly to **MPTC Candidates**, and providing **Admin** oversight with department analytics graphs.

## Features

- **Public Citizen Submission Form (No Login Required):**
  - Captures **Ward Number**, **Road Number / Street**, **Department Category**, **Urgency**, **Issue Summary & Description**, and optional **Citizen Contact**.
  - **7 Civic Departments:** `Roads`, `Electricity`, `Drainage`, `Water Supply`, `Street Lights`, `Garbage Collection`, and `Others`.
  - Auto-routes issues to the matching MPTC candidate by Ward Number (or lets citizens choose their MPTC candidate directly).
  - Generates a unique **Tracking Reference ID** (e.g., `MPTC-2026-0001`).
- **MPTC Candidate Directory & Public Status Tracker:**
  - Displays each candidate's **Name**, **Candidate Number**, **Constituency**, **Wards Covered**, and contact details.
  - Citizens can track status and read official remarks anytime via `/track`.
- **Role-Based Portals:**
  - **Multiple MPTC Candidates:** Self-registration (`/register`) with Candidate Name, Candidate Number, Wards Covered, Constituency, Phone, and Login (`/login`). Includes candidate dashboard with area KPIs, Hotspot Insights, interactive Department/Status/Ward graphs, status/remarks updates, and CSV export.
  - **Admin Portal:** Municipality-wide dashboard with Department, Status, and Candidate Workload graphs, candidate activation/deactivation, issue assignment/reassignment, filtering, and CSV export.

## Quick Start

```powershell
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

## Demo Login Credentials

- **MPD Admin:** Username `admin` / Password `Admin@123`
- **MPTC Candidate 1:** Username `ramesh_mptc` (or `MPTC-101`) / Password `Candidate@123`
- **MPTC Candidate 2:** Username `lakshmi_mptc` (or `MPTC-102`) / Password `Candidate@123`
- **MPTC Candidate 3:** Username `suresh_mptc` (or `MPTC-103`) / Password `Candidate@123`

## Run Tests

```powershell
pytest -v
```
