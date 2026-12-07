# Deploy to `clinic-server` (GCP)

| Field | Value |
|--------|--------|
| VM name | `clinic-server` |
| Zone | `us-central1-a` |
| External IP | **34.55.159.144** — **static** (`clinic-server-ip`, region `us-central1`) |
| Internal IP | 10.128.0.2 |
| App URL | **http://34.55.159.144:8000** |

Website (marketing, login, privacy, terms) and JSON API (`/api/v1/…`) are served by the same FastAPI app on port **8000**.

### Static external IP (done)

| Resource | Value |
|----------|--------|
| Address name | `clinic-server-ip` |
| Region | `us-central1` |
| IP | `34.55.159.144` |
| Status | `IN_USE` by `clinic-server` |

Promoted the live ephemeral IP to static (no app URL change):

```bash
gcloud config set project clinic-saas-516807
gcloud compute addresses create clinic-server-ip \
  --addresses=34.55.159.144 \
  --region=us-central1
```

List / verify: `gcloud compute addresses describe clinic-server-ip --region=us-central1`

## Night pause (save cost)

Attached policy **`clinic-night-pause`** on `clinic-server`:

| Action | Time (IST) |
|--------|------------|
| **Stop** | **11:00 PM** daily |
| **Start** | **8:00 AM** daily |

Timezone: `Asia/Kolkata`. Outside that window the site/API are offline. External IP is **reserved static** (`gcloud compute addresses describe clinic-server-ip --region=us-central1`) and stays **34.55.159.144** across stop/start.

To remove or change times:

```bash
gcloud config set project clinic-saas-516807
gcloud compute instances remove-resource-policies clinic-server --zone=us-central1-a --resource-policies=clinic-night-pause
# edit schedules:
gcloud compute resource-policies delete clinic-night-pause --region=us-central1
```

## One-time VM setup

1. **SSH access** — add your public key to `ubuntu` on the VM (GCP Console → Compute Engine → `clinic-server` → Edit → SSH keys), or use `gcloud compute ssh clinic-server --zone=us-central1-a`.

2. **Firewall** — allow TCP **22**, **80**, and **8000** (or map 80 → 8000 later with nginx).

3. **Install Docker** on Ubuntu, then clone and start:

```bash
sudo mkdir -p /opt/clinic-crm
sudo git clone https://github.com/Narayanan960080/clinic-crm.git /opt/clinic-crm
cd /opt/clinic-crm
cp .env.example .env   # edit secrets if needed
sudo docker compose up -d --build
```

4. **Verify**:

```bash
curl -s http://127.0.0.1:8000/api/v1/health
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/privacy
```

From your laptop: `http://34.55.159.144:8000/`

## GitHub Actions (optional)

Update repository secret **`GCP_HOST`** to **`34.55.159.144`** (current external IP).  
Keep `GCP_USER=ubuntu` and **`GCP_SSH_KEY`** as the **private key whose public half is on the VM** for user `ubuntu`.

If Actions shows `ssh: handshake failed` / `unable to authenticate`, regenerate or re-add the key on the VM (Metadata → SSH keys), then paste the matching private key into GitHub **Settings → Secrets → GCP_SSH_KEY**.

## Manual updates (when GitHub Actions SSH fails)

**GCP Console** → Compute Engine → **clinic-server** → **SSH** (browser), then:

```bash
cd /opt/clinic-crm && git fetch origin main && git reset --hard origin/main && docker compose build api && docker compose up -d
curl -s -o /dev/null -w "%{http_code}\n" -X PUT http://127.0.0.1:8000/api/v1/me/push-token -H "Content-Type: application/json" -d '{}'
# Expect 401/403 without Bearer token — not 404
```

Or: `cd /opt/clinic-crm && ./scripts/deploy.sh`

## Mobile app

Set **API base URL** to:

`http://34.55.159.144:8000`

(Privacy, terms and account deletion: `/privacy`, `/terms`, `/delete-account` on the same host.)