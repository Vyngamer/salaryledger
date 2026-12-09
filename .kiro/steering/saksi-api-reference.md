---
inclusion: auto
name: saksi-api-reference
description: Saksi API routes, request and response shapes, and who may call each one. Use when adding, changing or calling an /api endpoint, or when wiring a screen in static/js/api.js.
---

# Saksi API reference

Every route except those in `guard.PUBLIC` needs `Authorization: Bearer <token>` and a rule in `guard.RULES`.
Errors are `{error, message, status}`. Uploads are multipart, max 25 MB per request.

#[[file:docs/backend.md]]
