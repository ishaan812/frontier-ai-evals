# Deal Gauntlet — Static Frontend

Zero-build static site (`index.html`, `comparative.html`) built from live Valkyrie `deal-gauntlet/v1@3` scorecards (`results_valkyrie/`) and Devin CLI `devin:gemini-4-neon-high` runs (`results/B/devin:gemini-4-neon-high/hybrid/`).

- **Cloudflare Pages:** `npx wrangler pages deploy frontend --project-name frontier-ai-evals --branch main`
- **Local preview:** `python3 -m http.server 8080 --directory frontend`
- **Rebuild:** `python3 -m deal.build_frontend`
