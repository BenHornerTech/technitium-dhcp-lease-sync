# Technitium DHCP Reserved Lease Sync

A Python script to safely sync reserved DHCP leases from a source Technitium DNS server to a destination Technitium DNS server. 

Only **reserved leases** are synced; all other DHCP scope configurations (exclusions, ranges, options, etc.) are left completely untouched. 

This script is built around a **delta sync** approach: it compares the leases on the source and destination, and then applies only the necessary changes (adding new reservations, updating changed hostnames/IPs, and removing deleted reservations) while leaving unchanged reservations untouched.

> This project is based on the original script by [mrjackson](https://github.com/mrjackson/MiscScripts/blob/main/technitium_dhcp_scope_reserve_sync.py) - thanks for the inspiration.  This version is created with assistance from AI coding tools, please use with caution and test thoroughly before using in a production environment.

---

## Features
- **Delta Sync:** Adds, removes, or updates only what is different. Unchanged reservations are never touched, ensuring zero disruption to existing active leases.
- **Safe Update Order:** Adds new leases first, updates modified leases next, and removes deleted leases last.
- **Dry Run Support:** Review exactly what changes will be made before applying them.
- **Flexible Configuration:** Configure all options via environment variables or a `.env` file.

---

## Clustering & Token Synchronization

If your two Technitium DNS servers are configured in a cluster, they automatically synchronize user accounts and API tokens. 

This means:
1. You only need to create the API user and generate the API token once on your **primary** Technitium server.
2. The user and token will automatically sync to your **secondary** server.
3. You can use the **exact same token** for both `TDNS_SOURCE_TOKEN` and `TDNS_DEST_TOKEN`.

---

## Configuration

Configuration is loaded entirely from environment variables. You can define these in a `.env` file in the root of the project (a .env.example file is provided in this repo):

```env
# Server IP addresses or hostnames (Required)
TDNS_SOURCE_HOST=192.168.0.2
TDNS_DEST_HOST=192.168.0.3

# API tokens (Required)
# Create these in Technitium under Administration > Sessions > Create Token with DHCP scope permissions.
# If using a cluster, these will be identical.
TDNS_SOURCE_TOKEN=your_source_api_token
TDNS_DEST_TOKEN=your_destination_api_token

# API port and protocol (Optional - defaults shown)
# TDNS_PORT=5380
# TDNS_PROTOCOL=http
```

---

## Usage

### Option 1: Running Locally (Python Venv)

If running the script on a local computer:

1. **Clone the repository** and navigate to the directory:
   ```bash
   cd technitium-dhcp-lease-sync
   ```

2. **Create and activate a Python virtual environment** (recommended to avoid polluting system packages):
   - **macOS/Linux**:
     ```bash
     python3 -m venv venv
     source venv/bin/activate
     ```
   - **Windows**:
     ```cmd
     python -m venv venv
     venv\Scripts\activate
     ```
     *(Note: On Windows, use `python` or `py` instead of `python3`.)*

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Set up configuration**:
   Copy the example environment file and fill in your details:
   ```bash
   cp .env.example .env
   ```

5. **Load environment variables and run**:
   
   - **macOS/Linux**:
     To run a **Dry Run** (preview changes):
     ```bash
     export $(grep -v '^#' .env | xargs)
     python3 technitium-dhcp-lease-sync.py --dry-run
     ```

     To run a **Live Sync** (apply changes):
     ```bash
     export $(grep -v '^#' .env | xargs)
     python3 technitium-dhcp-lease-sync.py
     ```

   - **Windows (Command Prompt / PowerShell)**:
     Set the environment variables using your standard terminal commands or environment configuration before running the script:
     ```cmd
     python technitium-dhcp-lease-sync.py --dry-run
     ```

---

### Option 2: Running on Unraid (User Scripts + Docker)

Unraid's base OS is minimal and its python host package has missing dependencies. Running the script inside a lightweight Docker container is the cleanest way to execute it automatically on a schedule.

1. Install the **User Scripts** plugin from the Unraid App Store.
2. Go to **Settings > User Scripts** and click **Add New Script** (name it `technitium-dhcp-lease-sync`).
3. Click the script, select **Edit Script**, and paste the following bash wrapper:

```bash
#!/bin/bash

# 1. Define configuration environment variables
export TDNS_SOURCE_TOKEN="your_source_api_token"
export TDNS_DEST_TOKEN="your_destination_api_token"
export TDNS_SOURCE_HOST="192.168.0.2"
export TDNS_DEST_HOST="192.168.0.3"

# 2. Run inside a Python Docker container
# (If you want to preview changes first, add " --dry-run" to the end of the last line after sync.py)
docker run --rm \
  -e TDNS_SOURCE_TOKEN \
  -e TDNS_DEST_TOKEN \
  -e TDNS_SOURCE_HOST \
  -e TDNS_DEST_HOST \
  -v "/boot/config/plugins/user.scripts/scripts/technitium-dhcp-lease-sync/technitium-dhcp-lease-sync.py:/app/sync.py:ro" \
  python:3-slim /bin/sh -c "pip install -q --root-user-action=ignore requests && python /app/sync.py"
```
4. Save the `technitium-dhcp-lease-sync.py` file to your Unraid flash drive under this path:
   ```text
   /boot/config/plugins/user.scripts/scripts/technitium-dhcp-lease-sync/technitium-dhcp-lease-sync.py
   ```
5. Set the cron schedule in User Scripts (e.g., `*/5 * * * *` to run every 5 minutes).
6. After the script has done its first run, click **Log** next to the script in the User Scripts interface to verify it is running successfully.
