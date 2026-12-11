# Recall frontend

This React app lets students upload PDFs, choose which notes to search, and open a cited page in an in-browser viewer. The Docker image serves the built app with nginx; nginx forwards `/api/*` to FastAPI.

For normal use, follow the [repository quick start](../README.md#try-it-locally). To work on the UI, start the Compose stack from the repository root first, then run the commands below from `frontend/` with Node 22:

```sh
npm ci
npm run dev
```

Open <http://localhost:5173>. The Vite development server proxies `/api/*` to the default API port 8000. If you override that port in Compose, update the local proxy target accordingly. Keep development ports local.

```sh
npm run lint
npm run build
```

Use the [GIS sample](../samples/GEOS210_GIS_Lecture_Notes.pdf) to smoke-test upload, scoped search, and the PDF viewer. For the search flow and API, see [Architecture](../ARCHITECTURE.md).
