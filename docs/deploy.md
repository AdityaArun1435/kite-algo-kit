# Run it 24/7 on a server

A laptop that sleeps, closes its lid or loses Wi-Fi misses trading days. A small cloud server in Mumbai fixes that. It also gives you the **static IP** that SEBI's retail algo framework requires before Kite will accept API orders.

## Cost

An AWS Lightsail Linux instance in Mumbai (`ap-south-1`) with 1 GB RAM or more costs roughly $5 to $10 a month (₹450 to ₹850), with a free static IP while it's attached. Check current Lightsail pricing before you start.

## 1. Create the server

1. In the [Lightsail console](https://lightsail.aws.amazon.com), create an instance:
   - Region: **Mumbai**
   - Platform: Linux
   - Blueprint: **OS only, Ubuntu 24.04**
   - Plan: 1 GB RAM or more
2. Go to **Networking**, then **Create static IP**, and attach it to the instance.
3. Under **IPv4 Firewall**, keep only **SSH (22)**. Don't open ports 5000 or 8000.

## 2. Install

SSH in (the browser SSH button works) and run:

```bash
curl -fsSL https://raw.githubusercontent.com/AdityaArun1435/kite-algo-kit/main/deploy/setup_server.sh | bash
```

This script:
- sets the timezone to IST
- installs Docker
- enables the firewall
- clones the repo
- creates `data/` and `openalgo/`

## 3. Configure

- `openalgo/.env`: OpenAlgo's settings, including your Kite API key and secret. Follow the `.sample.env` in the [OpenAlgo repo](https://github.com/marketcalls/openalgo) and the Docker section of the OpenAlgo docs.
- `data/.env`: kite-algo-kit's secrets (OpenAlgo API key, Telegram, `DASHBOARD_TOKEN`).
- `data/config.yaml`: optional overrides.

```bash
cd kite-algo-kit
docker compose up -d --build
docker compose logs -f bot
```

## 4. Register the static IP with Zerodha

In the Kite developer console, add your Lightsail static IP to the app. Order endpoints only accept requests from whitelisted IPs. Data and login work without it, so paper trading runs either way.

## 5. Daily login and the dashboard, through an SSH tunnel

From your laptop:

```bash
ssh -L 5000:127.0.0.1:5000 -L 8000:127.0.0.1:8000 ubuntu@<your-static-ip>
```

Then open:
- **http://127.0.0.1:5000** for the Zerodha login. This works because the Kite redirect URL is `http://127.0.0.1:5000/zerodha/callback`.
- **http://127.0.0.1:8000** for the dashboard.

Nothing is reachable from the internet except SSH. If you want phone access, put the dashboard behind something like Tailscale or Cloudflare Access with a login. Never expose it directly.

## Updating

```bash
cd kite-algo-kit && git pull && docker compose up -d --build
```

Your data lives in `data/` and `openalgo/db/` and survives updates.
