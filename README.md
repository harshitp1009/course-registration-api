# Individual Assignment Phase 4

Cumulative FastAPI service for Phases 1–4, extended from the existing Phase 3 implementation.

## Run

Use Python 3.14 and one worker (all assignment state is held in memory).

```sh
python -m pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

Render build command: `pip install -r requirements.txt`

Render start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`

An optional `JWT_SECRET` environment variable supplies a persistent signing secret. Without it, the service generates a cryptographically random secret at process startup. Restarts clear registered users, catalog, histories, plans, rate limits and invalidate existing tokens. Admin is automatically seeded with the assignment-required `admin` / `admin` credentials.

## Phase 4 behavior

- Register returns 201 and stores a salted bcrypt password hash. Duplicate usernames return 409.
- Login returns a signed HS256 JWT with `sub`, `role`, `iat`, and a one-hour `exp`. Invalid credentials return 401.
- History import requires the exact owner, including for admin requests. Missing, invalid or expired tokens and ownership mismatches return 401.
- GET profile, GET plan and GET recommendations accept only the owner or admin. Missing and unauthorized tokens return 401.
- Audit report retains the Phase 3 result and uses a sliding 60-second window. Requests 1–10 succeed; the eleventh returns 429 plus Retry-After. Authenticated calls share a window by username, even after another login; unauthenticated calls use client IP.
- Recommendations normalize course codes, remove completed courses, and run Kahn's topological sort in breadth-first layers. Independent courses share a term; all prerequisites occur in earlier terms or completed history. Terms advance W → S → F → next year's W, starting in the current Toronto academic term or after the latest completed term, whichever is later. No course load limit was specified.
- Invalid catalogs with missing prerequisites or cycles return 409 instead of suggesting an impossible pathway.
- Earlier-phase catalog import, history/plan edits and audit calculations are retained. Access controls are added to the endpoints specified by Phase 4.

## Tests

```sh
python -m pip install black httpx pytest pytest-cov
python -m black --check main.py tests
python -m pytest -v --cov=main --cov-report=term-missing --cov-fail-under=80
```

With the service running, run the HTTP tests:

```sh
API_BASE_URL=http://127.0.0.1:8000 python -m pytest -v
```

The HTTP suite uses unique synthetic student accounts and imports a synthetic catalog/transcript. Eleven tests that inspect process internals or control time run only in the local unit suite. The supplied tests cover all five published Phase 4 grading categories, earlier-phase regression behavior, invalid tokens, salted hashes, concurrent rate limiting and the exact 60-second boundary. These are custom tests, not the instructor's hidden grader or selftest.zip. The Moodle instructions mention selftest.zip, but no attachment/download link was present on the instructions page when inspected on December 1, 2026.

## Moodle submission

Only submit `api_url.txt`, containing the bare Render service base URL, with no trailing slash or path. Add a truthful AI Interaction Log to the VPL Comments control. Source code and test logs are supporting files, not additional required VPL uploads. The published rubric allocates 25 points to auth, 20 to BOLA, 20 to RBAC, 20 to rate limiting and 15 to recommendations. Moodle displays the deadline as December 1, 2026 at 11:59 p.m. Toronto time, with three free evaluations and a 10% deduction per additional evaluation.

## Verified on December 1, 2026

- Local suite: 22 passed, 100% line coverage of main.py.
- Local HTTP suite: 11 passed, 11 intentionally skipped process-internal tests.
- Render HTTPS suite: 11 passed, 11 intentionally skipped process-internal tests.
- GitHub Actions: formatting, coverage and HTTP integration steps all succeeded for implementation commit 393bcdb7d77904ca7c5628cf0ba1fa910b36bae3.
- No Moodle submission or grader evaluation was performed.
