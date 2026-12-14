# MPTC Civic Connect (MPD Municipal Issue Portal)

A web application built with **Flask** (with **SQLite** locally and **PostgreSQL** support via `DATABASE_URL` in production) for collecting ward-level and road-level civic problems under the MPD / Municipality standard, routing them automatically to **MPTC Candidates**, and providing **Admin** oversight with department analytics graphs.

## Features

- **Public Citizen Submission Form (No Login Required):**
  - Captures **Ward Number**, **Road Number / Street**, **Department Category**, **Urgency**, **Issue Summary & Description**, optional **Problem Photo Upload** (up to 5 MB), and optional **Citizen Contact**.
  - **7 Civic Departments:** `Roads`, `Electricity`, `Drainage`, `Water Supply`, `Street Lights`, `Garbage Collection`, and `Others`.
  - Automatically routes issues to the matching MPTC candidate by Ward Number without exposing candidate names on public pages.
  - Generates a unique **Tracking Reference ID** (e.g., `MPTC-2026-0001`).
- **Public Status Tracker (`/track`):**
  - Citizens can track status, view uploaded problem photos, and read official remarks anytime via `/track`.
- **Role-Based Portals:**
  - **Multiple MPTC Candidates:** Self-registration (`/register`) with Candidate Name, Candidate Number, Wards Covered, Constituency, Phone, and Login (`/login`). Includes candidate dashboard with area KPIs, Hotspot Insights, interactive Department/Status/Ward graphs, problem photo previews, status/remarks updates, and CSV export.
  - **Admin Portal:** Municipality-wide dashboard with Department, Status, and Candidate Workload graphs, candidate activation/deactivation, issue assignment/reassignment, filtering, and CSV export.

## Quick Start (Local)

```powershell
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

## Deploy on Render (Recommended — Free Tier Ready)

This repo includes `[render.yaml](render.yaml)` with a **PostgreSQL** database (`mptc-civic-db`) and a **Gunicorn** web service (`mptc-civic-connect`):

1. Go to [Render](https://render.com) and sign in with GitHub.
2. Click **New + → Blueprint** (or **Web Service**).
3. Select your `vraja10/MPTC-Civic-Connect` repository.
4. Render automatically detects `render.yaml`, provisions the free PostgreSQL database, sets `DATABASE_URL` and `SECRET_KEY`, and runs `gunicorn app:app --bind 0.0.0.0:$PORT`.
   - *(If creating a Web Service manually instead of Blueprint: Build Command = `pip install -r requirements.txt`, Start Command = `gunicorn app:app`, and add `DATABASE_URL` + `SECRET_KEY` env vars.)*

## Deploy on Vercel

This repo includes `[vercel.json](vercel.json)` and `[api/index.py](api/index.py)`:

1. Create a free PostgreSQL database on [Neon](https://neon.tech) or [Supabase](https://supabase.com) and copy its `DATABASE_URL`.
2. Go to [Vercel](https://vercel.com), click **Add New → Project**, and import `vraja10/MPTC-Civic-Connect`.
3. In **Environment Variables**, add:
   - `DATABASE_URL` = your PostgreSQL connection string
   - `SECRET_KEY` = a random secret string
4. Click **Deploy**.

> **Note:** Uploaded problem photos are stored both in `uploads/` and base64-encoded in the database (`image_data` column), so photos persist even on ephemeral/serverless platforms like Render Free Tier and Vercel.

## Demo Login Credentials

- **MPD Admin:** Username `admin` / Password `Admin@123`
- **MPTC Candidate 1:** Username `ramesh_mptc` (or `MPTC-101`) / Password `Candidate@123`
- **MPTC Candidate 2:** Username `lakshmi_mptc` (or `MPTC-102`) / Password `Candidate@123`
- **MPTC Candidate 3:** Username `suresh_mptc` (or `MPTC-103`) / Password `Candidate@123`

## Run Tests

```powershell
pytest -v
```
