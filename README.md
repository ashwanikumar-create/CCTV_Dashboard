# CCTV Dashboard

## Dashboard sign-in

The backend loads dashboard credentials and NVR connection settings from the
root `.env` file when it starts. Keep this file private; it is excluded from
Git. To set up a fresh checkout, copy the example and replace its placeholders:

```sh
cp .env.example .env
# Edit .env with your dashboard login and NVR settings.
pm2 start ecosystem.config.js
```

To apply `.env` changes to an already-running backend:

```sh
pm2 restart ecosystem.config.js
```

`FRONTEND_ORIGINS` can also be set in `.env` to the complete frontend origin
(scheme, host, and port); separate multiple origins with commas.

The backend issues an HTTP-only session cookie that expires after 12 hours.
For HTTPS deployments, serve the backend over HTTPS too and set
`CCTV_COOKIE_SECURE=true` so browsers only send the cookie over HTTPS. Dashboard
data and camera-control API routes require a valid sign-in. Do not expose the
HTTP setup to untrusted networks; use HTTPS to protect passwords and sessions
in transit.
