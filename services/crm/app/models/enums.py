"""Fixed lists of choices used across the CRM."""

import enum

# ---------- customers ----------


class CustomerStatus(enum.StrEnum):
    lead = "lead"
    quoted = "quoted"
    active = "active"
    inactive = "inactive"
    lost = "lost"


class CustomerType(enum.StrEnum):
    residential = "residential"
    commercial = "commercial"


class ContactMethod(enum.StrEnum):
    phone = "phone"
    text = "text"
    email = "email"


class ContactKind(enum.StrEnum):
    phone = "phone"
    email = "email"
    other = "other"


class LeadSource(enum.StrEnum):
    referral = "referral"
    website = "website"
    existing_customer = "existing_customer"
    social_media = "social_media"
    signage = "signage"
    other = "other"


class BillingTerms(enum.StrEnum):
    due_on_receipt = "due_on_receipt"
    net_15 = "net_15"
    net_30 = "net_30"
    net_45 = "net_45"
    net_60 = "net_60"
    prepaid = "prepaid"
    other = "other"


# Days until an invoice is due, used when it is issued without a due date.
BILLING_TERMS_DAYS = {
    BillingTerms.due_on_receipt: 0,
    BillingTerms.net_15: 15,
    BillingTerms.net_30: 30,
    BillingTerms.net_45: 45,
    BillingTerms.net_60: 60,
    BillingTerms.prepaid: 0,
    BillingTerms.other: 0,
}


class ActivityType(enum.StrEnum):
    note = "note"
    call = "call"
    text = "text"
    email = "email"
    site_visit = "site_visit"
    follow_up = "follow_up"


# ---------- properties ----------


class PropertyType(enum.StrEnum):
    residential = "residential"
    commercial = "commercial"
    mixed = "mixed"
    other = "other"


class PropertyStatus(enum.StrEnum):
    active = "active"
    inactive = "inactive"


class SurfaceType(enum.StrEnum):
    asphalt = "asphalt"
    concrete = "concrete"
    gravel = "gravel"
    pavers = "pavers"
    other = "other"


class SizeCategory(enum.StrEnum):
    small = "small"
    medium = "medium"
    large = "large"
    extra_large = "extra_large"


class Difficulty(enum.StrEnum):
    easy = "easy"
    moderate = "moderate"
    difficult = "difficult"


class PhotoCategory(enum.StrEnum):
    general = "general"
    before_service = "before_service"
    after_service = "after_service"
    hazard = "hazard"
    damage = "damage"
    other = "other"


# ---------- services and pricing ----------


class ServiceCategory(enum.StrEnum):
    snow_plowing = "snow_plowing"
    shoveling = "shoveling"
    salting = "salting"
    snowblowing = "snowblowing"
    vehicle_cleanoff = "vehicle_cleanoff"
    driveway_staking = "driveway_staking"
    land_clearing = "land_clearing"
    site_preparation = "site_preparation"
    land_grading = "land_grading"
    dump_trailer = "dump_trailer"
    material_delivery = "material_delivery"
    other = "other"


class BillingUnit(enum.StrEnum):
    per_visit = "per_visit"
    per_storm = "per_storm"
    flat_rate = "flat_rate"
    hourly = "hourly"
    per_month = "per_month"
    per_season = "per_season"
    per_load = "per_load"
    per_cubic_yard = "per_cubic_yard"
    per_ton = "per_ton"
    per_unit = "per_unit"


class QuoteStatus(enum.StrEnum):
    draft = "draft"
    sent = "sent"
    accepted = "accepted"
    declined = "declined"
    expired = "expired"
    withdrawn = "withdrawn"


class AgreementStatus(enum.StrEnum):
    pending = "pending"
    active = "active"
    paused = "paused"
    ended = "ended"
    cancelled = "cancelled"


class BillingMethod(enum.StrEnum):
    per_visit = "per_visit"
    per_storm = "per_storm"
    monthly = "monthly"
    seasonal = "seasonal"
    on_completion = "on_completion"


# ---------- work ----------


class JobType(enum.StrEnum):
    """What kind of work a job is. Some types carry their own details."""

    snow = "snow"  # details: job_snow_details
    excavation = "excavation"  # details: job_excavation_details
    retaining_wall = "retaining_wall"  # details: job_retaining_wall_details
    hardscape = "hardscape"  # patios, walkways, steps
    land_clearing = "land_clearing"
    grading = "grading"
    hauling = "hauling"  # dump trailer, material delivery
    other = "other"


class SoilType(enum.StrEnum):
    topsoil = "topsoil"
    clay = "clay"
    sand = "sand"
    gravel = "gravel"
    ledge = "ledge"  # bedrock
    mixed = "mixed"


class WallMaterial(enum.StrEnum):
    segmental_block = "segmental_block"
    natural_stone = "natural_stone"
    boulder = "boulder"
    poured_concrete = "poured_concrete"
    timber = "timber"
    other = "other"


class JobStatus(enum.StrEnum):
    scheduled = "scheduled"
    in_progress = "in_progress"
    completed = "completed"
    cancelled = "cancelled"


# ---------- billing ----------


class InvoiceState(enum.StrEnum):
    """What staff set. The full status (paid, overdue, ...) is calculated."""

    draft = "draft"
    issued = "issued"
    void = "void"


class InvoiceStatus(enum.StrEnum):
    draft = "draft"
    issued = "issued"
    partially_paid = "partially_paid"
    paid = "paid"
    void = "void"
    overdue = "overdue"


class PaymentMethod(enum.StrEnum):
    cash = "cash"
    check = "check"
    card = "card"
    ach = "ach"
    venmo = "venmo"
    zelle = "zelle"
    other = "other"
