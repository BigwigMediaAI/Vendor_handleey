"""
Shared helper for resolving white-label vendor branding from a client_id.

Used by every PUBLIC endpoint that renders to an end-customer (review form,
event registration, etc.) so the page can show the vendor's app_name +
primary_color + logo_url instead of the default Critiquee branding.

Critiquee-owned clients (vendor_id=null) return the default branding so
the UI can apply the same branding logic uniformly without null checks.
"""
from typing import Optional

DEFAULT_BRANDING = {
    "app_name": "Critiquee",
    "primary_color": "#3b82f6",
    "logo_url": None,
    "is_white_label": False,
}


async def get_branding_for_client(db, client_id: Optional[str]) -> dict:
    """Resolve white-label branding from a client_id. Falls back to defaults
    when the client is Critiquee-owned, the vendor is inactive, or the
    record is missing."""
    if not client_id:
        return dict(DEFAULT_BRANDING)
    client = await db.clients.find_one(
        {"id": client_id},
        {"_id": 0, "vendor_id": 1},
    )
    vendor_id = (client or {}).get("vendor_id")
    if not vendor_id:
        return dict(DEFAULT_BRANDING)
    vendor = await db.vendors.find_one(
        {"id": vendor_id, "is_active": True},
        {"_id": 0, "app_name": 1, "primary_color": 1, "logo_url": 1, "login_slug": 1},
    )
    if not vendor:
        return dict(DEFAULT_BRANDING)
    return {
        "app_name": vendor.get("app_name") or "Critiquee",
        "primary_color": vendor.get("primary_color") or "#3b82f6",
        "logo_url": vendor.get("logo_url"),
        "login_slug": vendor.get("login_slug"),
        "is_white_label": True,
    }
