# Notes for contributors and coding agents

## Keep documentation/routes.md in step with the API

`documentation/routes.md` documents every route of both apps (crm and tracking), with the same
information as their `/docs` pages. It is generated, never edited by hand.

Whenever a change adds, removes or alters a route, a parameter, a request or response
schema, an enum, a summary or a docstring, regenerate it in the same commit:

```bash
pip install -r services/crm/requirements.txt -r services/tracking/requirements.txt
python scripts/routes_doc.py            # rewrite documentation/routes.md
python scripts/routes_doc.py --check    # what CI runs; fails if the file is stale
```

The `Routes doc` GitHub Actions check fails any pull request where the file is out of
date.

## Repository split

All UI code lives in the front-end repository (edesilets/ai-crm-tracker-frontend). This
repository holds the server side only: database, cache, API and their docs.
