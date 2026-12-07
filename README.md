# 10k-RAG-Analyst

A web app where users can ask questions across companies' SEC 10-K filings and
receive cited answers (or a clear abstention when the filings do not support one).

## Local run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# API (also serves web/dist when present)
uvicorn app.main:app --reload --port 8000

# Frontend (separate terminal)
cd web && npm install && npm run dev
```

## Free public deploy (one service on Render)

This repo ships a Dockerfile that builds the React UI, embeds the filing chunks,
and serves everything from one FastAPI process.

1. Push this repo to GitHub, including `data/chunks/` (needed for the image build).
2. Create a free account at [render.com](https://render.com).
3. **New → Blueprint** and connect the repo (it reads `render.yaml`),  
   or **New → Web Service → Docker** and point at the repo root.
4. Leave the plan on **Free**. Deploy.
5. Open the `*.onrender.com` URL Render gives you.

Notes:

- Free services sleep after ~15 minutes idle. The first request after sleep can
  take about a minute to wake.
- No credit card is required to start on Render's free plan.
- Rebuild the frontend locally with `cd web && npm run build` if you want
  `uvicorn` on your machine to serve the same one-service layout.
