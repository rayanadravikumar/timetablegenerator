# Constraint-Based College Timetable Generator

A complete Django web application using **Google OR-Tools CP-SAT** to generate conflict-free college timetables with configurable hard/soft constraints, manual entry editing with hard-constraint validation, CSV bulk import, version history, and Excel/PDF exports.

## Tech Stack
- **Backend:** Python 3.11+, Django, SQLite
- **Solver:** Google OR-Tools CP-SAT (`ortools`)
- **Frontend:** Django Templates + Bootstrap 5 + minimal JavaScript
- **Exports:** `openpyxl` (Excel `.xlsx`), `reportlab` (PDF `.pdf`)

## Setup & Run

1. **Create and activate a virtual environment:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Run migrations:**
   ```bash
   python manage.py migrate
   ```

4. **Seed demo data, sample constraints, and demo user:**
   ```bash
   python manage.py seed_demo
   ```
   - Demo login: `admin` / `admin123`

5. **Start the development server:**
   ```bash
   python manage.py runserver
   ```
   Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) in your browser.

## Class Allocation

Theory and tutorial allocations are for the whole section. Batch selection is only for labs: leave the batch blank to schedule a lab for the whole section (all batches at once), or select a batch to schedule that lab for the selected batch. Courses with both theory/tutorial and lab hours need a whole-section allocation for theory/tutorials; add batch allocations as needed for labs.

## Faculty Weekly Hours

Create designations in **Setup Data → Designations** by typing a designation name and its maximum weekly hours. Assign each faculty member a designation. For a faculty member with a special role such as HOD, Coordinator, or Dean, enable the special-designation option and enter the role name and its weekly maximum; that maximum replaces the regular designation maximum. Timetable generation strictly enforces the applicable maximum.

## Running Tests

```bash
python manage.py test scheduler
```
