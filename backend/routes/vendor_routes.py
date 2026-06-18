"""
Vendor (Reseller) routes for the multi-tenancy / white-label tier.

Architecture:
    Super Admin (you / Critiquee owner)
       └─ Vendors (resellers — this file)
            └─ Clients (existing businesses)
                 └─ Business Admins + Department Users

Three groups of endpoints live here:
  1. /api/vendors/*               — Super-admin-only CRUD over vendor records
  2. /api/vendor/*                — Logged-in vendor's self-service (their
                                    clients, their settings, their branding)
  3. /api/vendor-branding/{slug}  — PUBLIC (no auth) — returns the white-label
                                    branding for `/vendor/<slug>/login` page
                                    rendering

Existing pre-vendor clients keep `vendor_id = null` and remain under the
Super Admin. New clients created by a vendor inherit that vendor's id.
"""
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from database import db
from auth import (
    super_admin_only, vendor_only, get_current_user,
    hash_password, generate_business_key, generate_vendor_key,
)
from models import (
    ClientCreate, ClientUpdate, ResetPasswordRequest,
    VendorCreate, VendorUpdate, VendorSelfUpdate,
)

router = APIRouter()

# ─── Helpers ─────────────────────────────────────────────────────────────────

_SLUG_RE = re.compile(r"^[a-z0-9-]{3,40}$")


def _slugify(raw: str) -> str:
    """Convert any string to a URL-safe slug. Caller still validates length."""
    s = (raw or "").lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return re.sub(r"-+", "-", s).strip("-")


async def _ensure_unique_slug(slug: str, exclude_vendor_id: Optional[str] = None) -> None:
    if not slug or not _SLUG_RE.match(slug):
        raise HTTPException(
            status_code=400,
            detail="Login slug must be 3–40 chars, lowercase a-z, digits, and dashes only.",
        )
    if slug in {"login", "admin", "api", "review", "event", "pp", "tandc", "vendor", "vendor-admin", "super-admin"}:
        raise HTTPException(status_code=400, detail="That slug is reserved — pick another.")
    query = {"login_slug": slug}
    if exclude_vendor_id:
        query["id"] = {"$ne": exclude_vendor_id}
    if await db.vendors.find_one(query):
        raise HTTPException(status_code=400, detail=f"Login slug '{slug}' is already taken.")


def _clean_vendor(doc: dict) -> dict:
    doc.pop("_id", None)
    return doc


async def _attach_vendor_summary(vendor: dict) -> dict:
    vendor["client_count"] = await db.clients.count_documents({"vendor_id": vendor["id"]})
    vendor["admin_user"] = await db.users.find_one(
        {"vendor_id": vendor["id"], "role": "vendor"},
        {"_id": 0, "password_hash": 0},
    )
    return vendor


# ═══════════════════════════════════════════════════════════════════════════
# 1) /api/vendors  — SUPER ADMIN CRUD
# ═══════════════════════════════════════════════════════════════════════════

@router.get("")
async def list_vendors(_=Depends(super_admin_only)):
    cursor = db.vendors.find({}, {"_id": 0}).sort("created_at", -1)
    vendors = await cursor.to_list(500)
    for v in vendors:
        await _attach_vendor_summary(v)
    return vendors


@router.post("")
async def create_vendor(payload: VendorCreate, _=Depends(super_admin_only)):
    # email uniqueness across all users
    if await db.users.find_one({"email": payload.admin_email.lower()}):
        raise HTTPException(status_code=400, detail="Admin email already exists")

    # slug — auto-generate from name if not supplied
    raw_slug = payload.login_slug or _slugify(payload.name) or uuid.uuid4().hex[:8]
    slug = _slugify(raw_slug)[:40]
    await _ensure_unique_slug(slug)

    # vendor key — unique
    for _ in range(20):
        vkey = generate_vendor_key()
        if not await db.vendors.find_one({"vendor_key": vkey}):
            break
    else:
        raise HTTPException(status_code=500, detail="Unable to generate unique vendor key, retry")

    now = datetime.now(timezone.utc).isoformat()
    vendor_id = str(uuid.uuid4())
    vendor_doc = {
        "id": vendor_id,
        "vendor_key": vkey,
        "name": payload.name,
        "email": payload.email,
        "app_name": (payload.app_name or "Critiquee").strip()[:60],
        "login_slug": slug,
        "primary_color": payload.primary_color or "#3b82f6",
        "logo_url": payload.logo_url,
        "is_active": True,
        "created_at": now,
    }
    await db.vendors.insert_one(vendor_doc)
    vendor_doc.pop("_id", None)

    admin_user = {
        "id": str(uuid.uuid4()),
        "email": payload.admin_email.lower(),
        "password_hash": hash_password(payload.admin_password),
        "name": payload.admin_name,
        "role": "vendor",
        "vendor_id": vendor_id,
        "is_active": True,
        "created_at": now,
    }
    await db.users.insert_one(admin_user)
    admin_user.pop("_id", None)
    admin_user.pop("password_hash", None)

    return {**vendor_doc, "admin_user": admin_user}


@router.get("/{vendor_id}")
async def get_vendor(vendor_id: str, _=Depends(super_admin_only)):
    vendor = await db.vendors.find_one({"id": vendor_id}, {"_id": 0})
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    await _attach_vendor_summary(vendor)
    return vendor


@router.put("/{vendor_id}")
async def update_vendor(vendor_id: str, payload: VendorUpdate, _=Depends(super_admin_only)):
    existing = await db.vendors.find_one({"id": vendor_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Vendor not found")

    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "login_slug" in updates:
        new_slug = _slugify(updates["login_slug"])[:40]
        await _ensure_unique_slug(new_slug, exclude_vendor_id=vendor_id)
        updates["login_slug"] = new_slug
    if "app_name" in updates:
        updates["app_name"] = updates["app_name"].strip()[:60] or "Critiquee"

    if updates:
        await db.vendors.update_one({"id": vendor_id}, {"$set": updates})
    refreshed = await db.vendors.find_one({"id": vendor_id}, {"_id": 0})
    return _clean_vendor(refreshed)


@router.post("/{vendor_id}/reset-password")
async def reset_vendor_password(vendor_id: str, req: ResetPasswordRequest, _=Depends(super_admin_only)):
    res = await db.users.update_one(
        {"vendor_id": vendor_id, "role": "vendor"},
        {"$set": {"password_hash": hash_password(req.new_password)}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Vendor admin user not found")
    return {"message": "Password reset successfully"}


@router.delete("/{vendor_id}")
async def delete_vendor(vendor_id: str, _=Depends(super_admin_only)):
    has_clients = await db.clients.count_documents({"vendor_id": vendor_id})
    if has_clients:
        raise HTTPException(
            status_code=400,
            detail=f"Vendor still owns {has_clients} client(s). Reassign or delete those first.",
        )
    await db.vendors.delete_one({"id": vendor_id})
    await db.users.delete_many({"vendor_id": vendor_id, "role": "vendor"})
    return {"message": "Vendor deleted"}
