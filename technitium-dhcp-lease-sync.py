#!/usr/bin/env python3
"""
Technitium DHCP Reserved Lease Sync

Syncs reserved DHCP leases from a source Technitium DNS server to a
destination server. Only reserved leases are synced - all other DHCP
scope configuration (exclusions, ranges, options) is left untouched.

Usage:
  python3 technitium-dhcp-lease-sync.py               # sync for real
  python3 technitium-dhcp-lease-sync.py --dry-run     # preview changes only

Configuration is loaded from environment variables:
  TDNS_SOURCE_HOST  - Source server IP or hostname (required)
  TDNS_DEST_HOST    - Destination server IP or hostname (required)
  TDNS_SOURCE_TOKEN - API token for the source server (required)
  TDNS_DEST_TOKEN   - API token for the destination server (required)
  TDNS_PORT         - API port (default: 5380)
  TDNS_PROTOCOL     - http or https (default: http)
"""

import argparse
import os
import sys
import logging
import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SOURCE_HOST = os.environ.get("TDNS_SOURCE_HOST")
DEST_HOST = os.environ.get("TDNS_DEST_HOST")
SOURCE_TOKEN = os.environ.get("TDNS_SOURCE_TOKEN")
DEST_TOKEN = os.environ.get("TDNS_DEST_TOKEN")
PORT = os.environ.get("TDNS_PORT", "5380")
PROTOCOL = os.environ.get("TDNS_PROTOCOL", "http")
DRY_RUN = False

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("dhcp-lease-sync")

# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def api_request(host, token, endpoint, params=None):
    """Make a GET request to a Technitium DNS API endpoint.

    Returns the parsed JSON response or raises on error.
    """
    url = f"{PROTOCOL}://{host}:{PORT}/api/{endpoint}"
    req_params = {"token": token}
    if params:
        req_params.update(params)

    resp = requests.get(url, params=req_params, timeout=30)
    resp.raise_for_status()

    data = resp.json()
    if data.get("status") != "ok":
        raise RuntimeError(
            f"API error from {host} ({endpoint}): "
            f"status={data.get('status')}, response={data.get('response')}"
        )
    return data


def get_scopes(host, token):
    """Return the list of DHCP scopes on *host*."""
    data = api_request(host, token, "dhcp/scopes/list")
    return data["response"]["scopes"]


def get_reserved_leases(host, token, scope_name):
    """Return the reserved-lease list for *scope_name* on *host*."""
    data = api_request(host, token, "dhcp/scopes/get", {"name": scope_name})
    return data["response"].get("reservedLeases", [])


# ---------------------------------------------------------------------------
# Comparison helper
# ---------------------------------------------------------------------------

def lease_key(lease):
    """Return a hashable tuple that uniquely represents a reserved lease."""
    return (
        lease.get("hardwareAddress", ""),
        lease.get("address", ""),
        lease.get("hostName", ""),
        lease.get("comments", ""),
    )


def format_lease(lease):
    """Return a human-readable one-line summary of a lease."""
    hw = lease.get("hardwareAddress", "??")
    ip = lease.get("address", "??")
    name = lease.get("hostName", "")
    comment = lease.get("comments", "")
    parts = [f"{hw} -> {ip}"]
    if name:
        parts.append(name)
    if comment:
        parts.append(f"({comment})")
    return "  ".join(parts)


# ---------------------------------------------------------------------------
# Sync operations
# ---------------------------------------------------------------------------

def remove_reserved_lease(scope_name, lease):
    """Remove a single reserved lease from the destination scope."""
    hw = lease.get("hardwareAddress", "unknown")
    api_request(DEST_HOST, DEST_TOKEN, "dhcp/scopes/removeReservedLease", {
        "name": scope_name,
        "hardwareAddress": hw,
    })


def add_reserved_lease(scope_name, lease):
    """Add a single reserved lease to the destination scope."""
    params = {
        "name": scope_name,
        "hardwareAddress": lease["hardwareAddress"],
        "ipAddress": lease["address"],
    }
    # Only include optional fields when present
    hostname = lease.get("hostName")
    if hostname:
        params["hostName"] = hostname
    comments = lease.get("comments")
    if comments:
        params["comments"] = comments

    api_request(DEST_HOST, DEST_TOKEN, "dhcp/scopes/addReservedLease", params)


def sync_scope(scope_name):
    """Sync reserved leases for a single scope from source to destination.

    Uses delta sync: only adds, removes, or updates the individual
    reservations that differ.  Unchanged reservations are never touched.
    """
    log.info("Checking scope: %s", scope_name)

    source_leases = get_reserved_leases(SOURCE_HOST, SOURCE_TOKEN, scope_name)

    # Verify the scope exists on the destination
    try:
        dest_leases = get_reserved_leases(DEST_HOST, DEST_TOKEN, scope_name)
    except Exception as e:
        log.error(
            "Scope '%s' not found on destination %s (skipping): %s",
            scope_name, DEST_HOST, e,
        )
        return

    # Build lookup dicts keyed by MAC address for detailed comparison
    source_by_mac = {l.get("hardwareAddress", ""): l for l in source_leases}
    dest_by_mac = {l.get("hardwareAddress", ""): l for l in dest_leases}

    # Compare by content (set-based), not by list position
    source_set = {lease_key(l) for l in source_leases}
    dest_set = {lease_key(l) for l in dest_leases}

    if source_set == dest_set:
        log.info(
            "Scope '%s': %d reserved leases already in sync",
            scope_name, len(source_leases),
        )
        return

    # Calculate the differences
    source_macs = set(source_by_mac.keys())
    dest_macs = set(dest_by_mac.keys())
    to_add = source_macs - dest_macs
    to_remove = dest_macs - source_macs
    common_macs = source_macs & dest_macs
    to_update = {
        mac for mac in common_macs
        if lease_key(source_by_mac[mac]) != lease_key(dest_by_mac[mac])
    }
    unchanged = len(common_macs) - len(to_update)

    log.info(
        "Scope '%s': %d to add, %d to remove, %d to update, %d unchanged",
        scope_name, len(to_add), len(to_remove), len(to_update), unchanged,
    )

    # --- Report what will change ---

    if to_add:
        log.info("  Leases to ADD to destination:")
        for mac in sorted(to_add):
            log.info("    + %s", format_lease(source_by_mac[mac]))

    if to_remove:
        log.info("  Leases to REMOVE from destination:")
        for mac in sorted(to_remove):
            log.info("    - %s", format_lease(dest_by_mac[mac]))

    if to_update:
        log.info("  Leases to UPDATE on destination:")
        for mac in sorted(to_update):
            log.info("    ~ src: %s", format_lease(source_by_mac[mac]))
            log.info("      dst: %s", format_lease(dest_by_mac[mac]))

    if DRY_RUN:
        log.info(
            "Scope '%s': DRY RUN - no changes made. "
            "Run without --dry-run to apply.",
            scope_name,
        )
        return

    # --- Apply changes (delta sync) ---
    errors = 0

    # Step 1: Add new reservations (safe - no existing entry to disrupt)
    for mac in sorted(to_add):
        try:
            add_reserved_lease(scope_name, source_by_mac[mac])
            log.info("    + Added: %s", format_lease(source_by_mac[mac]))
        except Exception as e:
            log.error("    ! Failed to add %s: %s", mac, e)
            errors += 1

    # Step 2: Update changed reservations (remove old, add new per lease)
    for mac in sorted(to_update):
        try:
            remove_reserved_lease(scope_name, dest_by_mac[mac])
            add_reserved_lease(scope_name, source_by_mac[mac])
            log.info("    ~ Updated: %s", format_lease(source_by_mac[mac]))
        except Exception as e:
            log.error("    ! Failed to update %s: %s", mac, e)
            errors += 1

    # Step 3: Remove deleted reservations (last - least disruptive)
    for mac in sorted(to_remove):
        try:
            remove_reserved_lease(scope_name, dest_by_mac[mac])
            log.info("    - Removed: %s", format_lease(dest_by_mac[mac]))
        except Exception as e:
            log.error("    ! Failed to remove %s: %s", mac, e)
            errors += 1

    if errors:
        log.warning("Scope '%s': sync complete with %d error(s)", scope_name, errors)
    else:
        log.info("Scope '%s': sync complete", scope_name)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    global DRY_RUN

    parser = argparse.ArgumentParser(
        description="Sync reserved DHCP leases between Technitium DNS servers."
    )
    parser.add_argument(
        "--dry-run", "-n",
        action="store_true",
        help="Compare source and destination and show what would change, "
             "without making any modifications.",
    )
    args = parser.parse_args()
    DRY_RUN = args.dry_run

    if not SOURCE_HOST or not DEST_HOST or not SOURCE_TOKEN or not DEST_TOKEN:
        log.error(
            "Required environment variables are missing. TDNS_SOURCE_HOST, "
            "TDNS_DEST_HOST, TDNS_SOURCE_TOKEN, and TDNS_DEST_TOKEN must all "
            "be set. See .env.example for details."
        )
        sys.exit(1)

    mode = "DRY RUN" if DRY_RUN else "LIVE"
    log.info("DHCP reserved-lease sync [%s]: %s -> %s", mode, SOURCE_HOST, DEST_HOST)

    try:
        source_scopes = get_scopes(SOURCE_HOST, SOURCE_TOKEN)
    except Exception as e:
        log.error("Failed to list scopes on source %s: %s", SOURCE_HOST, e)
        sys.exit(1)

    for scope in source_scopes:
        try:
            sync_scope(scope["name"])
        except Exception as e:
            log.error("Error syncing scope '%s': %s", scope["name"], e)

    log.info("All scopes processed")


if __name__ == "__main__":
    main()