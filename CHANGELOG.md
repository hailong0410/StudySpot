# Changelog

## 1.0.1 - Rollback exercise

- Make the dedicated production rollback probe return HTTP 503 during the drill. Regular health, browsing and reporting stay available.

## 1.0.0

- Show the latest crowd and noise observation on each search card.
- Display observation timestamps in Nashville local time and refresh reports every five seconds while visible.
- Expose build and database readiness at /health.
- Add a one-command Docker Compose setup with persistent local observation storage.
