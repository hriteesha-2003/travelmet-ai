# contracts

Generated API contract (T-008). Do not edit by hand.

- `openapi.json`: written by `apps/api/scripts/export_openapi.py` from the FastAPI app.
- TypeScript types: generated from it into `apps/web/src/lib/api/generated/` by `npm run gen:api`.

After changing an API route or model:

```
cd apps/api; python scripts/export_openapi.py
cd apps/web; npm run gen:api
```

Commit both. CI fails if either is out of date.
