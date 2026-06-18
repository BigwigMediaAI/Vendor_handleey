"""
Vendor SELF routes — endpoints the logged-in vendor uses to manage their
own clients and branding. All routes here require `role=vendor` and
auto-scope by `user.vendor_id` to prevent cross-vendor data leakage.

Also exposes ONE public endpoint (no auth) for white-label login pages:
    GET /api/vendor-branding/{slug}
"""
import uuid
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException

from database import db
from auth import vendor_only, hash_password, generate_business_key, get_current_user
from encryption import encrypt_token, decrypt_token, is_encrypted
from models import ClientCreate, ClientUpdate, ResetPasswordRequest, VendorSelfUpdate
from routes.vendor_routes import _ensure_unique_slug, _slugify, _clean_vendor

# Reuse the demo seeder so vendor-created clients also get a starter dataset.
try:
    from routes.seed_routes import seed_demo_data  # type: ignore
except ImportError:
    async def seed_demo_data(*_args, **_kwargs):  # pragma: no cover
        return None

router = APIRouter()


# ─── Helpers ─────────────────────────────────────────────────────────────────

async def _my_vendor(user) -> dict:
    vendor_id = user.get("vendor_id")
    if not vendor_id:
        raise HTTPException(status_code=403, detail="No vendor context")
    vendor = await db.vendors.find_one({"id": vendor_id}, {"_id": 0})
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor record missing")
    if not vendor.get("is_active", True):
        raise HTTPException(status_code=403, detail="Vendor account is inactive")
    return vendor


# ═══════════════════════════════════════════════════════════════════════════
# Vendor's own clients (mirrors superadmin client routes but scoped)
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/clients")
async def list_my_clients(user=Depends(vendor_only)):
    vendor_id = user["vendor_id"]
    clients = await db.clients.find({"vendor_id": vendor_id}, {"_id": 0}).to_list(1000)
    for c in clients:
        c["review_count"] = await db.reviews.count_documents({"client_id": c["id"]})
        c["admin_user"] = await db.users.find_one(
            {"client_id": c["id"], "role": "business_admin"},
            {"_id": 0, "password_hash": 0},
        )
    return clients


@router.post("/clients")
async def create_my_client(req: ClientCreate, user=Depends(vendor_only)):
    vendor_id = user["vendor_id"]
    if await db.users.find_one({"email": req.admin_email.lower()}):
        raise HTTPException(status_code=400, detail="Admin email already exists")

    client_id = str(uuid.uuid4())
    branch_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    for _ in range(20):
        bkey = generate_business_key()
        if not await db.clients.find_one({"business_key": bkey}):
            break

    await db.branches.insert_one({
        "id": branch_id, "client_id": client_id, "name": "Main Branch",
        "address": "", "is_active": True, "brand_tone": "professional",
        "language": "English", "approval_required": True,
        "do_dont_rules": [], "reply_templates": [], "created_at": now,
    })

    client = {
        "id": client_id, "business_key": bkey,
        "vendor_id": vendor_id,
        "name": req.name, "business_type": req.business_type, "email": req.email,
        "enabled_platforms": req.enabled_platforms,
        "locations": [{"id": branch_id, "name": "Main Branch", "address": "", "is_active": True}],
        "is_active": True, "brand_tone": "professional", "language": "English",
        "approval_required": True, "do_dont_rules": [], "reply_templates": [],
        "created_at": now,
    }
    await db.clients.insert_one(client)
    client.pop("_id", None)
    await db.users.insert_one({
        "id": str(uuid.uuid4()), "email": req.admin_email.lower(),
        "password_hash": hash_password(req.admin_password),
        "name": req.admin_name, "role": "business_admin", "client_id": client_id,
        "is_active": True, "created_at": now,
    })

    try:
        await seed_demo_data(client_id, branch_id)
    except Exception:
        pass

    return client


@router.get("/clients/{client_id}")
async def get_my_client(client_id: str, user=Depends(vendor_only)):
    client = await db.clients.find_one(
        {"id": client_id, "vendor_id": user["vendor_id"]}, {"_id": 0},
    )
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    client["admin_user"] = await db.users.find_one(
        {"client_id": client_id, "role": "business_admin"},
        {"_id": 0, "password_hash": 0},
    )
    return client


@router.put("/clients/{client_id}")
async def update_my_client(client_id: str, req: ClientUpdate, user=Depends(vendor_only)):
    existing = await db.clients.find_one(
        {"id": client_id, "vendor_id": user["vendor_id"]}, {"_id": 0},
    )
    if not existing:
        raise HTTPException(status_code=404, detail="Client not found")
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    if updates:
        await db.clients.update_one({"id": client_id}, {"$set": updates})
    return {"message": "Client updated"}


@router.post("/clients/{client_id}/reset-password")
async def reset_my_client_admin_password(
    client_id: str, req: ResetPasswordRequest, user=Depends(vendor_only),
):
    owner_check = await db.clients.find_one(
        {"id": client_id, "vendor_id": user["vendor_id"]}, {"_id": 0, "id": 1},
    )
    if not owner_check:
        raise HTTPException(status_code=404, detail="Client not found")
    res = await db.users.update_one(
        {"client_id": client_id, "role": "business_admin"},
        {"$set": {"password_hash": hash_password(req.new_password)}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Admin user not found")
    return {"message": "Password reset successfully"}


# ═══════════════════════════════════════════════════════════════════════════
# Vendor's own settings & stats
# ═══════════════════════════════════════════════════════════════════════════

@router.get("/me")
async def get_my_vendor(user=Depends(vendor_only)):
    vendor = await _my_vendor(user)
    # Mask the Places API key — never expose the raw value back to the client.
    raw_key = vendor.get("google_places_api_key")
    if raw_key and is_encrypted(raw_key):
        raw_key = decrypt_token(raw_key)
    vendor["google_places_api_key_set"] = bool(raw_key)
    vendor["google_places_api_key_masked"] = (f"…{raw_key[-6:]}" if raw_key else None)
    vendor.pop("google_places_api_key", None)
    return vendor


@router.put("/me")
async def update_my_vendor(payload: VendorSelfUpdate, user=Depends(vendor_only)):
    vendor = await _my_vendor(user)
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "login_slug" in updates:
        new_slug = _slugify(updates["login_slug"])[:40]
        await _ensure_unique_slug(new_slug, exclude_vendor_id=vendor["id"])
        updates["login_slug"] = new_slug
    if "app_name" in updates:
        updates["app_name"] = (updates["app_name"] or "").strip()[:60] or "Critiquee"
    if "google_places_api_key" in updates:
        raw = (updates["google_places_api_key"] or "").strip()
        updates["google_places_api_key"] = encrypt_token(raw) if raw else None
    if updates:
        await db.vendors.update_one({"id": vendor["id"]}, {"$set": updates})
    refreshed = await db.vendors.find_one({"id": vendor["id"]}, {"_id": 0})
    # Same masking treatment as GET /me
    rk = refreshed.get("google_places_api_key")
    if rk and is_encrypted(rk):
        rk = decrypt_token(rk)
    refreshed["google_places_api_key_set"] = bool(rk)
    refreshed["google_places_api_key_masked"] = (f"…{rk[-6:]}" if rk else None)
    refreshed.pop("google_places_api_key", None)
    return _clean_vendor(refreshed)


@router.get("/stats")
async def my_stats(user=Depends(vendor_only)):
    vid = user["vendor_id"]
    client_ids = [c["id"] async for c in db.clients.find({"vendor_id": vid}, {"_id": 0, "id": 1})]
    total = len(client_ids)
    active = await db.clients.count_documents({"vendor_id": vid, "is_active": True})
    total_reviews = await db.reviews.count_documents({"client_id": {"$in": client_ids}}) if client_ids else 0
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    new_this_week = await db.clients.count_documents({"vendor_id": vid, "created_at": {"$gte": week_ago}})
    return {
        "total_clients": total,
        "active_clients": active,
        "total_reviews": total_reviews,
        "new_this_week": new_this_week,
    }


# ═══════════════════════════════════════════════════════════════════════════
# Public branding endpoint — used by /vendor/<slug>/login
# Mounted at /api/vendor-branding/{slug}
# ═══════════════════════════════════════════════════════════════════════════

public_branding_router = APIRouter()


@public_branding_router.get("/{slug}")
async def get_branding_by_slug(slug: str):
    slug = (slug or "").lower().strip()
    vendor = await db.vendors.find_one(
        {"login_slug": slug, "is_active": True},
        {"_id": 0, "app_name": 1, "logo_url": 1, "primary_color": 1, "login_slug": 1, "name": 1},
    )
    if not vendor:
        # Return a 200 with `exists=false` rather than 404 so the login page
        # can fall back to the default Critiquee branding gracefully.
        return {"exists": False, "app_name": "Critiquee", "primary_color": "#3b82f6", "logo_url": None, "login_slug": slug}
    return {
        "exists": True,
        "app_name": vendor.get("app_name") or "Critiquee",
        "primary_color": vendor.get("primary_color") or "#3b82f6",
        "logo_url": vendor.get("logo_url"),
        "login_slug": vendor["login_slug"],
        "vendor_name": vendor.get("name"),
    }
