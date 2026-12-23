# Folio

**Bracketed real-estate photos in, balanced HDR images out, with a deterministic check on every AI edit before anyone sees it.**

![Before/after slider: the 0 EV frame on the left has a blown-out window; the fused result on the right recovers the view](docs/screenshots/01-before-after.png)

<sub>Screenshots come from the app running locally in demo mode, on computer-generated rooms (`scripts/make_demo_brackets.py`). The AI step is off in demo mode, so the "after" here is the deterministic OpenCV composite.</sub>

## What it does

Real-estate photographers shoot every room 3, 5 or 7 times at different exposures, because no single frame can hold both a bright window and a dim corner. Folio takes a whole shoot dropped into the browser and:

1. **Groups the photos into scenes** from EXIF capture time and exposure data, with a Gemini visual fallback when EXIF is missing.
2. **Uploads them straight to storage** with signed URLs, so the API never relays image bytes.
3. **Checks that each group really is one scene** before merging anything, then aligns and fuses the brackets into an HDR composite.
4. **Optionally refines the composite with Gemini**, and only keeps the edit if it passes a structural check against the original.
5. **Puts everything in a review queue.** Anything the checks were unsure about is flagged and shows the reason. Approved images export as a ZIP.

| Scene grouping from EXIF | Review queue with a flagged scene |
|---|---|
| ![Nine uploads grouped into three scenes, each showing -2/0/+2 EV with shutter speed](docs/screenshots/02-scene-grouping.png) | ![Two approved images ready for export; one scene flagged by the same-scene check, with the reason shown](docs/screenshots/03-review-queue.png) |

## How it works

```mermaid
flowchart LR
    A[Browser<br/>drop a shoot] -->|EXIF grouping| B[Signed PUT uploads<br/>to Cloud Storage]
    B --> C[POST /finalize-job<br/>one deterministic job per scene<br/>budget charged in a Firestore transaction]
    C --> D[Cloud Tasks<br/>one named task per job]
    D --> E{Same-scene check<br/>SIFT + MAGSAC++}
    E -- fails --> F[Flag for review<br/>show median bracket]
    E -- passes --> G[AlignMTB + Mertens fusion<br/>deterministic composite]
    G --> H{Gemini key set?}
    H -- no: demo mode --> R[Review queue]
    H -- yes --> I[Gemini edit<br/>composite + darkest bracket]
    I --> J{Structural gate<br/>inlier ratio + void grid}
    J -- passes --> R
    J -- fails, retries left --> I
    J -- 4 attempts failed --> K[Return composite<br/>flagged for a person] --> R
    F --> R
```

The backend is hexagonal: use cases in `backend/core` depend on ports (`IDatabase`, `IBlobStorage`, `ITaskQueue`), with Google Cloud adapters for production and in-memory or on-disk adapters for local runs and tests. More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/how-folio-works.md](docs/how-folio-works.md).

## Engineering decisions worth a look

**The AI output is never trusted by default.** Generative image models will quietly move a doorway or invent a window. After every Gemini edit, [`compute_structural_diff`](backend/core/generation_loop.py) matches SIFT features between the composite and the edit, fits a MAGSAC++ homography, and rejects the edit if fewer than 12% of matches are inliers, or if more than 55% of a 10×10 grid has no inliers (a large region that was repainted). A rejected edit is retried, up to four attempts in total. If none pass, the user gets the unedited composite, flagged for a person, with the score of every attempt saved. Blank, featureless walls are treated as "uncertain", not as failures, so they don't cause false rejections.

**A cheap check runs before the expensive one.** [`bracket_consistency.py`](backend/core/bracket_consistency.py) refuses to merge brackets that aren't the same shot. It checks aspect ratio, size, SIFT/MAGSAC++ matches with limits on shift, scale, rotation and perspective, and falls back to a colour check when walls have too few features. A mismatched group is flagged with the reason instead of being fused into a smeared image. You can see it working in the review screenshot above: the demo kitchen's +2 EV frame is so overexposed that it matched too few features, so the scene went to a person.

**Model cost is controlled.** Each edit sends **two images instead of six**: the fused composite and the darkest bracket, which carries the window detail. The earlier design sent the composite plus all five brackets ([cost plan](docs/plans/2026-04-22-001-refactor-cost-optimization-plan.md)). Files are uploaded to Gemini once, outside the retry loop. Each customer has a **monthly budget** (default $50, estimated at $0.135 per scene). It is charged in a **Firestore transaction** at finalize time, so two concurrent requests can't both spend the last of it.

**Jobs are idempotent.** The browser sends an idempotency key with each batch. Every scene gets a job id derived from `(customer, key, scene index)`, and that id is also the Cloud Tasks task name. A retried request reuses the existing job, and a duplicate enqueue is rejected by Cloud Tasks itself. Keys are scoped per customer, so two customers can't collide on the same key.

**Tenancy and transport are locked down.** With `APP_ENV=production` (which `deploy.sh` sets), every route that reads customer data or costs money requires a Firebase ID token. Only session-code generation and validation stay public. Result URLs are short-lived signed URLs that are refreshed before they expire, and only for blobs the caller's agency owns. `/jobs/process` verifies the Cloud Tasks OIDC token in the app, because the service has to stay publicly reachable for the web client.

**Reviewed results improve later edits.** Before/after pairs that a user approves can be stored as few-shot examples for that agency's later Gemini edits, after passing the same same-scene check.

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, Zustand, exifr, JSZip; English, Slovak, Spanish, Italian and Greek; light and dark themes |
| Backend | Python, FastAPI, OpenCV (SIFT, MAGSAC++, AlignMTB, Mertens fusion), NumPy, Pillow / pillow-heif |
| AI | Google Gemini (`google-genai`) for optional refinement and visual grouping fallback |
| Cloud | Cloud Run, Cloud Storage (48-hour lifecycle rule), Firestore, Cloud Tasks, Firebase Auth, Secret Manager |
| Tests | pytest + pytest-cov (100% line and branch coverage enforced on `backend/core` and `backend/main.py`), Vitest + Testing Library, Playwright |

## Quick start (local demo mode, no cloud account)

Demo mode runs the whole pipeline on your machine. Uploads are stored on disk and served by the API, data is held in memory, sign-in is skipped, and **the Gemini step is off**, so you see the deterministic OpenCV composite.

```bash
# 1. Backend (from the repo root)
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
LOCAL_BLOB_DIR=.local-blobs uvicorn backend.main:app --port 8080

# 2. Sample brackets: three synthetic rooms x three exposures, with EXIF
python scripts/make_demo_brackets.py demo-brackets

# 3. Frontend (new terminal)
cd frontend
cp .env.example .env.local        # NEXT_PUBLIC_DEMO_MODE=true
npm install
npm run dev                       # open http://localhost:3000
```

Drop the nine files from `demo-brackets/` onto the page, click **Enhance Photos**, then review and export.

![Upload screen in dark mode](docs/screenshots/04-upload-dark.png)

To enable AI refinement, set `GEMINI_API_KEY` for the backend. For production, `./deploy.sh` provisions the Cloud Tasks queue, the bucket with CORS and the 48-hour lifecycle rule, the Cloud Run services and the environment variables. See `backend/.env.example` for the full list.

<img src="docs/screenshots/05-mobile-review.png" alt="Review queue on a phone-sized screen" width="260" align="right">

## Tests

```bash
# Backend: 196 tests, coverage gate at 100%
pip install -r backend/requirements.txt -r backend/requirements-test.txt
cd backend && PYTHONPATH=.. python -m pytest

# Frontend: 146 tests
cd frontend && npm test

# End-to-end (Playwright; starts both servers)
npm install && npx playwright test
```

One backend test runs on real bracketed photos and skips itself when the sample folder is missing. The repo doesn't include those photos.

## Status and roadmap

Folio is a **beta**. It is complete end to end and has deploy scripts for Google Cloud. This public build runs in demo mode.

Known gaps, from the [adversarial review](docs/reviews/2026-04-adversarial-review.json) and since:

- [ ] Processing failures are recorded on the job but return HTTP 200 to Cloud Tasks, so Cloud Tasks doesn't retry them. Return 5xx for retryable errors.
- [ ] A worker killed by running out of memory leaves its job in `PROCESSING`. Add a lease or timeout and a dead-letter queue.
- [ ] The structural gate's thresholds (12% inliers, 55% void) were tuned by hand. Measure false-accept and false-reject rates on a labelled set.
- [ ] Unlike the pre-merge check, the post-edit gate doesn't limit how far the homography may shift or scale the image.
- [ ] Single-photo "scenes" are rejected instead of passed through.
- [ ] Run the Playwright suite in CI.

<br clear="right">

## Repository layout

```
backend/
  core/              use cases, ports, CV pipeline, structural gate, auth
  infrastructure/    Firestore / GCS / Cloud Tasks adapters, in-memory + local-disk adapters
  tests/             pytest suite
frontend/src/        Next.js app, components, Zustand stores, i18n
e2e/                 Playwright specs
scripts/             demo data generator
docs/                architecture notes, design plans, review, screenshots
deploy.sh            idempotent GCP deployment
```
