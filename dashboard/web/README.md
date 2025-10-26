# Dashboard Frontend Scaffold

The dashboard UI is intended to be a lightweight Next.js app that consumes the FastAPI backend.

## Suggested Setup
1. Initialize a Next.js project within this directory:
   ```bash
   pnpm create next-app@latest web-client
   ```
2. Configure API proxying to the FastAPI server (`/dashboard/api`).
3. Implement real-time widgets for:
   - Current positions, PnL, leverage.
   - Risk halts and throttle state.
   - Recent fills and LLM decisions.

Telemetry endpoints can be sourced from Prometheus metrics exposed by the FastAPI service.
