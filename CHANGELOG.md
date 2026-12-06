# Changelog

## 1.2.1

- Use Find a spot now as the single search button. It applies the filters and ranks matches using recent reports.

## 1.2.0

- Add Find a spot now to rank matching spaces by recent noise and crowd reports.

## 1.1.0

- Add optional six-digit email sign-in for Vanderbilt reporters.
- Limit signed-in reporting by verified account and study space.

## 1.0.4

- Hide unverified power outlet information on campus room pages.
- Explain the shared-network cooldown on the anonymous report retry screen.

## 1.0.3

- Link directly to the report form on a study space page.
- Keep crowd and noise selections if a report is rate-limited, and show when it can be sent again.

## 1.0.2

- Add the Cheek Reading Room and Central Library Study Room 405 to the official campus catalog.
- Label campus outlet availability as unverified.

## 1.0.1 - Rollback exercise

- Make the dedicated production rollback probe return HTTP 503 during the drill. Regular health, browsing and reporting stay available.

## 1.0.0

- Show the latest crowd and noise observation on each search card.
- Display observation timestamps in Nashville local time and refresh reports every five seconds while visible.
- Expose build and database readiness at /health.
- Add a one-command Docker Compose setup with persistent local observation storage.
