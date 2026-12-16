"""Fills an empty CRM database with made-up data for testing and demos.

Run inside the crm container (see README, "Demo data"):

    docker compose exec crm python -m app.cli seed-demo

Everything is invented. Names, companies, street addresses and emails come from
Faker (emails only at example.com/.net/.org); phone numbers use the 555-01xx range
reserved for fiction. Streets are placed in real towns around Burlington, Vermont,
with coordinates near each town. No table gets more than
MAX_ROWS rows. The data hangs together the way real data would: accepted quotes
became agreements with copied prices, snow-event jobs are priced from those
agreements, completed jobs are invoiced, and payments never exceed a balance.
"""

import io
import itertools
import random
import secrets
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from faker import Faker
from PIL import Image, ImageDraw
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import storage
from .addresses import address_key
from .config import LOCAL_TIMEZONE
from .db import today
from .models import (
    BILLING_TERMS_DAYS,
    Activity,
    ActivityType,
    Agreement,
    AgreementPrice,
    AgreementPriceTier,
    AgreementStatus,
    BillingMethod,
    BillingTerms,
    BillingUnit,
    ContactKind,
    ContactMethod,
    Customer,
    CustomerContact,
    CustomerStatus,
    CustomerType,
    Difficulty,
    Invoice,
    InvoiceItem,
    InvoiceState,
    Job,
    JobCallback,
    JobExcavationDetails,
    JobItem,
    JobRetainingWallDetails,
    JobSnowDetails,
    JobStatus,
    JobType,
    LeadSource,
    Payment,
    PaymentMethod,
    PhotoCategory,
    Property,
    PropertyPhoto,
    PropertyStatus,
    PropertyType,
    Quote,
    QuoteItem,
    QuoteItemTier,
    QuoteStatus,
    Service,
    ServiceCategory,
    SizeCategory,
    SnowEvent,
    SoilType,
    SurfaceType,
    User,
    WallMaterial,
)
from .pricing import PricingError, price_service
from .security import hash_password

MAX_ROWS = 100
DEFAULT_CUSTOMERS = 60
CENTS = Decimal("0.01")


class SeedError(Exception):
    pass


# ---------- places ----------


@dataclass(frozen=True)
class Town:
    name: str
    postal_code: str
    lat: float
    lon: float
    # How far properties can be from the centre, in degrees. Burlington and
    # Shelburne lean east so nothing lands in Lake Champlain.
    lat_span: float = 0.025
    lon_west: float = 0.03
    lon_east: float = 0.03


TOWNS = [
    Town("Burlington", "05401", 44.4759, -73.2121, 0.02, 0.0, 0.03),
    Town("South Burlington", "05403", 44.4669, -73.1709, 0.02, 0.015, 0.03),
    Town("Winooski", "05404", 44.4917, -73.1857, 0.008, 0.01, 0.01),
    Town("Essex Junction", "05452", 44.4906, -73.1110),
    Town("Williston", "05495", 44.4378, -73.0687),
    Town("Shelburne", "05482", 44.3809, -73.2273, 0.025, 0.0, 0.04),
    Town("Colchester", "05446", 44.5439, -73.1479),
    Town("Richmond", "05477", 44.4048, -72.9993),
    Town("Milton", "05468", 44.6398, -73.1104),
    Town("Hinesburg", "05461", 44.3292, -73.1104),
    Town("Jericho", "05465", 44.5048, -72.9965),
]
STATE = "VT"

# Extra services for the land and hardscape side of the business.
EXTRA_SERVICES = [
    ("Paver patio installation", ServiceCategory.other, BillingUnit.flat_rate, "4800"),
    ("Retaining wall", ServiceCategory.other, BillingUnit.flat_rate, "6500"),
    ("Walkway installation", ServiceCategory.other, BillingUnit.flat_rate, "2200"),
    ("Excavation", ServiceCategory.site_preparation, BillingUnit.hourly, "145"),
    (
        "Mulch delivery",
        ServiceCategory.material_delivery,
        BillingUnit.per_cubic_yard,
        "48",
    ),
    (
        "Crushed stone delivery",
        ServiceCategory.material_delivery,
        BillingUnit.per_ton,
        "42",
    ),
]
# Hardscape and land projects: (title, main service, quantity, job type).
PROJECTS = [
    ("Paver patio", "Paver patio installation", "1", JobType.hardscape),
    ("Front walkway", "Walkway installation", "1", JobType.hardscape),
    ("Retaining wall", "Retaining wall", "1", JobType.retaining_wall),
    ("Garden wall", "Retaining wall", "1", JobType.retaining_wall),
    ("Foundation dig", "Excavation", "14", JobType.excavation),
    ("Driveway base prep", "Site preparation", "8", JobType.excavation),
    ("Backyard regrade", "Land grading", "6", JobType.grading),
    ("Lot clearing", "Land clearing", "10", JobType.land_clearing),
    ("Stone delivery", "Crushed stone delivery", "14", JobType.hauling),
    ("Mulch delivery", "Mulch delivery", "8", JobType.hauling),
]
EXCAVATION_PURPOSES = {
    "Foundation dig": ["Garage foundation", "House addition footing", "Shed pad"],
    "Driveway base prep": ["Driveway base", "Parking area expansion"],
}
WALL_BLOCKS = [
    "Segmental block, charcoal blend",
    "Segmental block, tan/brown blend",
    "Split-face block, gray",
    "Tumbled block, sandstone color",
]

HAZARDS = [
    "Low stone wall along the east edge of the driveway",
    "Buried propane line marked with a red stake",
    "Steep drop-off past the turnaround",
    "Granite curbing on both sides; plow carefully",
    "Septic cover in the side yard, do not push snow onto it",
    "Overhead wires low over the garage apron",
    "Ice forms at the bottom of the hill by the mailbox",
]
ACCESS = [
    "Gate code 4417",
    "Use the side entrance off the back road",
    "Key in the lockbox by the shed (code with the office)",
    "Dog in the yard; stay in the truck until the owner calls it in",
    "Park on the street, the driveway is too narrow for the trailer",
]
STORAGE = [
    "Push snow to the north side of the lot",
    "Pile on the lawn left of the garage",
    "Back corner by the dumpster enclosure",
    "Into the field behind the barn",
]
WORK_NOTES = [
    "Plowed and back-dragged the garage doors.",
    "Cleared driveway and turnaround, salted the walkway.",
    "Heavy wet snow at the end of the driveway from the town plow.",
    "Cleared lot and entrances, salted the steps.",
    "Second pass after drifting.",
    "Light coverage, quick visit.",
]
CALLBACK_REASONS = [
    "Town plow refilled the end of the driveway",
    "Customer asked for the mailbox area to be cleared",
    "Ice on the walkway, needs another salt application",
    "Drifting across the parking lot entrance",
    "Missed the back steps",
]
ACTIVITY_NOTES = {
    ActivityType.call: [
        "Called about pricing for the season.",
        "Asked whether we can start earlier in the morning.",
        "Left a voicemail about the quote.",
    ],
    ActivityType.email: [
        "Sent the seasonal agreement for signature.",
        "Emailed photos of the finished work.",
        "Sent a reminder about the open invoice.",
    ],
    ActivityType.text: [
        "Texted that the crew is on the way.",
        "Customer texted a photo of the drift by the garage.",
    ],
    ActivityType.site_visit: [
        "Walked the property and measured the driveway.",
        "Looked at the drainage problem behind the house.",
    ],
    ActivityType.note: [
        "Prefers a call over email.",
        "Wants the walkway cleared before 7 AM on weekdays.",
        "Asked about a patio for next spring.",
    ],
    ActivityType.follow_up: [
        "Follow up on the quote next week.",
        "Check in before the first storm.",
    ],
}
STAFF = [
    ("Owen Desrochers", "owen"),
    ("Maya Lachance", "maya"),
    ("Luke Bissonnette", "luke"),
    ("Tessa Paquette", "tessa"),
]

# Snow events: (season, days after 1 November, hours long, inches, kind).
# Season 0 is the winter we're in (or the one just past), -1 the one before.
# Storms that haven't happened yet are skipped.
SNOW_EVENTS = [
    (-1, 41, 14, "6.5", "nor'easter"),
    (-1, 66, 8, "3.0", "clipper"),
    (-1, 84, 20, "11.0", "blizzard"),
    (-1, 101, 10, "4.5", "squall"),
    (-1, 117, 16, "8.0", "storm"),
    (-1, 131, 12, "5.5", "snow"),
    (-1, 140, 18, "14.0", "nor'easter"),
    (0, 23, 9, "3.5", "first snow"),
    (0, 37, 14, "7.0", "storm"),
    (0, 44, 16, "9.5", "nor'easter"),
    (0, 72, 12, "6.0", "storm"),
    (0, 95, 18, "10.5", "nor'easter"),
    (0, 120, 10, "4.0", "snow"),
]


# ---------- helpers ----------


class Budget:
    """Counts rows per table so none goes over MAX_ROWS."""

    def __init__(self, db: Session):
        self.counts: dict[type, int] = {}
        self.db = db

    def room(self, model: type) -> int:
        if model not in self.counts:
            self.counts[model] = self.db.scalar(select(func.count()).select_from(model))
        return MAX_ROWS - self.counts[model]

    def take(self, model: type, n: int = 1) -> bool:
        """Reserve n rows; False (and nothing reserved) if they don't fit."""
        if self.room(model) < n:
            return False
        self.counts[model] += n
        return True


def money(value: Decimal | str | float) -> Decimal:
    return Decimal(str(value)).quantize(CENTS, rounding=ROUND_HALF_UP)


def local_dt(day: date, hour: int = 9, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=LOCAL_TIMEZONE)


def season_start(on: date) -> date:
    """1 November of the winter that `on` falls in."""
    return date(on.year if on.month >= 7 else on.year - 1, 11, 1)


class Generator:
    def __init__(self, db: Session, rng: random.Random, fake: Faker, photos: bool):
        self.db = db
        self.rng = rng
        self.fake = fake
        self.photos = photos
        self.budget = Budget(db)
        self.today = today()
        self.used_addresses: set[str] = set()  # address_key values
        self.used_names: set[tuple[str, str]] = set()
        self.phone_suffixes = iter(rng.sample(range(100), 100))
        self.services: dict[str, Service] = {}
        self.staff: list[User] = []
        self.home_town: dict[Customer, Town] = {}
        self.agreements: list[Agreement] = []
        self.quote_of: dict[Agreement, Quote] = {}
        self.project_of: dict[Agreement, tuple[str, JobType]] = {}
        # Projects are dealt in turn (shuffled), so every kind of job shows up.
        self.projects = itertools.cycle(rng.sample(PROJECTS, len(PROJECTS)))
        self.quoted_customers: set[Customer] = set()

    # ----- small pieces -----

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def days_ago(self, lo: int, hi: int) -> date:
        return self.today - timedelta(days=self.rng.randint(lo, hi))

    def person(self) -> tuple[str, str]:
        while True:
            name = (self.fake.first_name(), self.fake.last_name())
            if name not in self.used_names:
                self.used_names.add(name)
                return name

    def phone(self) -> str | None:
        # 555-0100 to 555-0199 are reserved for fiction in the US.
        suffix = next(self.phone_suffixes, None)
        if suffix is None:
            return None
        area = self.rng.choice(["802", "802", "802", "518"])
        return f"({area}) 555-01{suffix:02d}"

    def coords(self, town: Town) -> tuple[float, float]:
        lat = town.lat + self.rng.uniform(-town.lat_span, town.lat_span)
        lon = town.lon + self.rng.uniform(-town.lon_west, town.lon_east)
        return round(lat, 6), round(lon, 6)

    def address(self) -> tuple[str, Town, float, float]:
        town = self.rng.choice(TOWNS)
        while True:
            street = f"{self.rng.randint(2, 980)} {self.fake.street_name()}"
            # The same key the API uses, so "Oak Street" and "Oak St" clash here too.
            key = address_key(street, None, town.name, STATE, town.postal_code)
            if key not in self.used_addresses:
                self.used_addresses.add(key)
                break
        return street, town, *self.coords(town)

    # ----- tables -----

    def add_staff(self) -> None:
        for full_name, handle in STAFF:
            email = f"{handle}@example.com"
            if self.db.scalar(select(User).where(User.email == email)):
                continue
            if not self.budget.take(User):
                break
            # A random password nobody knows. Reset it with `set-password` to log in.
            user = User(
                email=email,
                full_name=full_name,
                is_admin=False,
                password_hash=hash_password(secrets.token_urlsafe(24)),
            )
            self.db.add(user)
        self.db.flush()
        self.staff = list(self.db.scalars(select(User).where(User.is_active)))

    def add_services(self) -> None:
        for name, category, unit, rate in EXTRA_SERVICES:
            exists = self.db.scalar(select(Service).where(Service.name == name))
            if exists or not self.budget.take(Service):
                continue
            self.db.add(
                Service(
                    name=name,
                    category=category,
                    billing_unit=unit,
                    default_rate=Decimal(rate),
                )
            )
        self.db.flush()
        self.services = {s.name: s for s in self.db.scalars(select(Service))}

    def add_customers(self, count: int) -> list[Customer]:
        statuses = (
            [CustomerStatus.active] * 10
            + [CustomerStatus.quoted] * 3
            + [CustomerStatus.lead] * 3
            + [CustomerStatus.inactive] * 2
            + [CustomerStatus.lost] * 2
        )
        customers = []
        for _ in range(count):
            if not self.budget.take(Customer):
                break
            first, last = self.person()
            commercial = self.chance(0.2)
            status = self.rng.choice(statuses)
            first_contact = (
                self.days_ago(420, 900)
                if status == CustomerStatus.inactive
                else self.days_ago(20, 720)
            )
            street, town, _, _ = self.address()
            customer = Customer(
                first_name=first,
                last_name=last,
                company_name=(self.fake.company() if commercial else None),
                customer_type=(
                    CustomerType.commercial if commercial else CustomerType.residential
                ),
                status=status,
                preferred_contact_method=self.rng.choice(list(ContactMethod)),
                lead_source=self.rng.choice(list(LeadSource)),
                first_contacted_on=first_contact,
                follow_up_on=(
                    self.today + timedelta(days=self.rng.randint(1, 21))
                    if status in (CustomerStatus.lead, CustomerStatus.quoted)
                    else None
                ),
                billing_street=street,
                billing_city=town.name,
                billing_state=STATE,
                billing_postal_code=town.postal_code,
                billing_terms=(
                    self.rng.choice(
                        [BillingTerms.net_15, BillingTerms.net_30, BillingTerms.net_45]
                    )
                    if commercial
                    else self.rng.choice(
                        [BillingTerms.due_on_receipt, BillingTerms.net_15]
                    )
                ),
                notes=self.rng.choice(
                    [None, None, "Referred by a neighbour.", "Snowbird Jan-Mar."]
                ),
                created_at=local_dt(first_contact, self.rng.randint(8, 17)),
            )
            self.home_town[customer] = town  # where the house is, if residential
            self.db.add(customer)
            customers.append(customer)
        self.db.flush()
        return customers

    def add_contacts(self, customers: list[Customer]) -> None:
        # Everyone gets a phone first, then emails while there is room.
        for customer in customers:
            phone = self.phone()
            if phone and self.budget.take(CustomerContact):
                customer.contacts.append(
                    CustomerContact(
                        kind=ContactKind.phone,
                        value=phone,
                        label="mobile",
                        is_primary=True,
                    )
                )
        for customer in customers:
            if not self.budget.take(CustomerContact):
                break
            handle = f"{customer.first_name}.{customer.last_name}".lower()
            handle = "".join(c for c in handle if c.isalnum() or c == ".")
            customer.contacts.append(
                CustomerContact(
                    kind=ContactKind.email,
                    # safe_domain_name: example.com, .net or .org only.
                    value=f"{handle}@{self.fake.safe_domain_name()}",
                    is_primary=True,
                )
            )
        self.db.flush()

    def add_properties(self, customers: list[Customer]) -> list[Property]:
        properties = []
        # One property each first; then second sites for commercial customers.
        plan = [
            (c, True)
            for c in customers
            if not (c.status == CustomerStatus.lead and self.chance(0.15))
        ]
        plan += [
            (c, False)
            for c in customers
            if c.customer_type == CustomerType.commercial and self.chance(0.6)
        ]
        for customer, home in plan:
            if not self.budget.take(Property):
                break
            commercial = customer.customer_type == CustomerType.commercial
            if home and not commercial:
                # The billing address is the house.
                street, town = customer.billing_street, self.home_town[customer]
                lat, lon = self.coords(town)
            else:
                street, town, lat, lon = self.address()
            if commercial:
                name = "Main lot" if home else f"{town.name} location"
            else:
                name = "Home" if home else "Rental"
            size = self.rng.choice(list(SizeCategory))
            prop = Property(
                customer=customer,
                name=name,
                status=(
                    PropertyStatus.inactive
                    if customer.status == CustomerStatus.inactive
                    else PropertyStatus.active
                ),
                property_type=(
                    PropertyType.commercial if commercial else PropertyType.residential
                ),
                street=street,
                street2=("Unit B" if self.chance(0.05) else None),
                city=town.name,
                state=STATE,
                postal_code=town.postal_code,
                latitude=lat,
                longitude=lon,
                driveway_length_ft=Decimal(self.rng.randrange(30, 400, 5)),
                driveway_surface=self.rng.choice(list(SurfaceType)),
                size_category=size,
                service_difficulty=self.rng.choice(list(Difficulty)),
                estimated_service_minutes=self.rng.choice([15, 20, 30, 45, 60, 90]),
                access_instructions=self.rng.choice([None, None, *ACCESS]),
                snow_storage_locations=self.rng.choice(STORAGE),
                hazards=self.rng.choice([None, *HAZARDS]),
                parking_restrictions=(
                    "No parking on the street during storms"
                    if self.chance(0.2)
                    else None
                ),
                created_at=customer.created_at,
            )
            self.db.add(prop)
            properties.append(prop)
        self.db.flush()
        return properties

    def _snow_items(self, prop: Property) -> list[dict]:
        """Price lines for a winter quote, scaled to the property's size."""
        scale = {
            SizeCategory.small: 1,
            SizeCategory.medium: 1.3,
            SizeCategory.large: 1.8,
            SizeCategory.extra_large: 2.6,
        }[prop.size_category]
        if prop.property_type == PropertyType.commercial:
            scale *= 2
        base = Decimal(self.rng.choice([40, 45, 50, 55])) * Decimal(str(scale))
        items = [
            {
                "service": self.services["Snow plowing"],
                "tiers": [
                    (Decimal("0"), Decimal("6"), money(base)),
                    (Decimal("6"), Decimal("12"), money(base * Decimal("1.5"))),
                    (Decimal("12"), None, money(base * Decimal("2.2"))),
                ],
            }
        ]
        if self.chance(0.6):
            items.append(
                {
                    "service": self.services["Salting"],
                    "rate": money(
                        Decimal(self.rng.choice([20, 25, 30])) * Decimal(scale)
                    ),
                }
            )
        elif self.chance(0.4):
            items.append(
                {
                    "service": self.services["Shoveling"],
                    "rate": money(self.rng.choice([25, 30, 35])),
                }
            )
        return items

    def _hardscape_items(self) -> tuple[str, JobType, list[dict]]:
        title, service_name, qty, job_type = next(self.projects)
        service = self.services[service_name]
        rate = service.default_rate or Decimal(self.rng.choice([95, 110, 125]))
        rate = money(rate * Decimal(str(self.rng.uniform(0.8, 1.3))))
        items = [{"service": service, "rate": rate, "quantity": Decimal(qty)}]
        stone = self.services["Crushed stone delivery"]
        if service != stone and job_type != JobType.hauling and self.chance(0.5):
            items.append(
                {
                    "service": stone,
                    "rate": self.services["Crushed stone delivery"].default_rate,
                    "quantity": Decimal(self.rng.randint(4, 18)),
                }
            )
        return title, job_type, items

    def add_quotes_and_agreements(self, properties: list[Property]) -> None:
        status_for = {
            CustomerStatus.active: QuoteStatus.accepted,
            CustomerStatus.inactive: QuoteStatus.accepted,
            CustomerStatus.quoted: QuoteStatus.sent,
            CustomerStatus.lost: QuoteStatus.declined,
            CustomerStatus.lead: QuoteStatus.draft,
        }
        this_season = season_start(self.today)
        last_season = date(this_season.year - 1, 11, 1)
        for prop in properties:
            customer = prop.customer
            if customer.status == CustomerStatus.lead and self.chance(0.5):
                continue
            # Accepted quotes lean to land work so every project type gets a job.
            hardscape = self.chance(
                0.35 if customer.status == CustomerStatus.active else 0.2
            )
            job_type = JobType.snow
            if hardscape:
                title, job_type, items = self._hardscape_items()
            else:
                title, items = "Snow removal", self._snow_items(prop)
            tiers = sum(len(i.get("tiers", ())) for i in items)
            if not (
                self.budget.room(Quote) >= 1
                and self.budget.room(QuoteItem) >= len(items)
                and self.budget.room(QuoteItemTier) >= tiers
            ):
                continue
            status = status_for[customer.status]
            if status == QuoteStatus.sent and self.chance(0.2):
                status = QuoteStatus.expired
            # Customers who left had last winter's agreement only.
            issued = (
                last_season - timedelta(days=self.rng.randint(10, 40))
                if customer.status == CustomerStatus.inactive
                or (status == QuoteStatus.accepted and self.chance(0.6))
                else max(customer.first_contacted_on, self.days_ago(5, 60))
            )
            if status == QuoteStatus.accepted and not hardscape:
                # A snow agreement must start before winter.
                issued = min(issued, this_season - timedelta(days=12))
            issued = max(issued, customer.first_contacted_on)
            if issued > self.today:
                issued = self.today
            agreement_needed = status == QuoteStatus.accepted
            if agreement_needed and not (
                self.budget.room(Agreement) >= 1
                and self.budget.room(AgreementPrice) >= len(items)
                and self.budget.room(AgreementPriceTier) >= tiers
            ):
                continue
            self.budget.take(Quote)
            self.budget.take(QuoteItem, len(items))
            self.budget.take(QuoteItemTier, tiers)

            sent = issued + timedelta(days=1) if status != QuoteStatus.draft else None
            decided = sent + timedelta(days=self.rng.randint(2, 10)) if sent else None
            quote = Quote(
                property=prop,
                title=f"{title} - {prop.street}",
                status=status,
                issued_on=issued,
                expires_on=issued + timedelta(days=30),
                sent_on=sent,
                accepted_on=decided if status == QuoteStatus.accepted else None,
                closed_on=(
                    decided
                    if status in (QuoteStatus.declined, QuoteStatus.expired)
                    else None
                ),
                notes=None if hardscape else "Price per visit by snowfall depth.",
                created_at=local_dt(issued, 10),
            )
            activation = None if hardscape else Decimal(self.rng.choice([1, 2, 2, 3]))
            for pos, item in enumerate(items, 1):
                service = item["service"]
                unit = BillingUnit.per_visit if not hardscape else service.billing_unit
                quote.items.append(
                    QuoteItem(
                        position=pos,
                        service_id=service.id,
                        description=service.name,
                        billing_unit=unit,
                        quantity=item.get("quantity", Decimal(1)),
                        unit_price=item.get("rate"),
                        activation_depth_in=activation if pos == 1 else None,
                        tiers=[
                            QuoteItemTier(min_depth_in=lo, max_depth_in=hi, rate=r)
                            for lo, hi, r in item.get("tiers", ())
                        ],
                    )
                )
            self.db.add(quote)
            self.quoted_customers.add(customer)

            if agreement_needed:
                self.budget.take(Agreement)
                self.budget.take(AgreementPrice, len(items))
                self.budget.take(AgreementPriceTier, tiers)
                self.db.flush()  # the agreement needs the quote's id
                agreement = self._agreement(
                    quote, items, hardscape, activation, decided
                )
                self.project_of[agreement] = (title, job_type)
        self.db.flush()

    def _agreement(self, quote, items, hardscape, activation, accepted_on) -> Agreement:
        prop = quote.property
        inactive = prop.customer.status == CustomerStatus.inactive
        if hardscape:
            start = accepted_on + timedelta(days=self.rng.randint(7, 40))
            done = start + timedelta(days=self.rng.randint(2, 10))
            ended = done < self.today
            status = AgreementStatus.ended if ended else AgreementStatus.active
            end = done if ended else None
            name = quote.title.split(" - ")[0]
            method = BillingMethod.on_completion
        else:
            start = max(season_start(accepted_on + timedelta(days=30)), accepted_on)
            status = AgreementStatus.ended if inactive else AgreementStatus.active
            end = date(start.year + 1, 4, 30) if inactive else None
            name = "Snow removal"
            method = BillingMethod.per_visit
        agreement = Agreement(
            property=prop,
            quote_id=quote.id,
            name=name,
            status=status,
            start_date=start,
            end_date=end,
            activation_depth_in=activation,
            billing_method=method,
            instructions=prop.snow_storage_locations if not hardscape else None,
            special_terms=(
                "Seasonal, renews each November unless cancelled."
                if not hardscape
                else None
            ),
            created_at=local_dt(accepted_on, 15),
        )
        for item, qi in zip(items, quote.items, strict=True):
            agreement.prices.append(
                AgreementPrice(
                    service_id=qi.service_id,
                    billing_unit=qi.billing_unit,
                    rate=qi.unit_price,
                    activation_depth_in=None,
                    effective_from=start,
                    tiers=[
                        AgreementPriceTier(min_depth_in=lo, max_depth_in=hi, rate=r)
                        for lo, hi, r in item.get("tiers", ())
                    ],
                )
            )
        self.db.add(agreement)
        self.agreements.append(agreement)
        self.quote_of[agreement] = quote
        return agreement

    def add_snow_events(self) -> list[SnowEvent]:
        events = []
        now = datetime.now(LOCAL_TIMEZONE)
        current = season_start(self.today)
        for season, offset, hours, inches, kind in SNOW_EVENTS:
            first = date(current.year + season, 11, 1)
            start = local_dt(
                first + timedelta(days=offset), self.rng.choice([1, 4, 16, 20])
            )
            # Started at least 6 hours ago, so crews are out for the newest one.
            if start > now - timedelta(hours=6):
                continue
            if not self.budget.take(SnowEvent):
                break
            end = start + timedelta(hours=hours)
            event = SnowEvent(
                name=f"{start:%b %-d} {kind}",
                started_at=start,
                ended_at=end if end < now else None,
                snowfall_in=Decimal(inches),
                notes=(
                    "Heavy, wet snow. Extra salt on walkways."
                    if Decimal(inches) >= 9
                    else None
                ),
            )
            self.db.add(event)
            events.append(event)
        self.db.flush()
        return events

    def add_snow_jobs(self, events: list[SnowEvent]) -> list[Job]:
        snow_agreements = [
            a for a in self.agreements if a.billing_method == BillingMethod.per_visit
        ]
        jobs: list[Job] = []
        # Work on a storm from the last two days is still under way.
        recent = datetime.now(LOCAL_TIMEZONE) - timedelta(days=2)
        latest = events[-1] if events and events[-1].started_at > recent else None
        # Spread the job and job-item budgets across events (keeping some for
        # hardscape jobs), newest first so the current storm has work on the board.
        if not snow_agreements or not events:
            return jobs
        avg_items = sum(len(a.prices) for a in snow_agreements) / len(snow_agreements)
        fits = min(
            self.budget.room(Job) - 8, (self.budget.room(JobItem) - 12) / avg_items
        )
        per_event = max(1, int(fits // len(events)))
        for event in reversed(events):
            day = event.started_at.date()
            eligible = [
                a
                for a in snow_agreements
                if a.covers(day) and (a.activation_depth_in or 0) <= event.snowfall_in
            ]
            self.rng.shuffle(eligible)
            for agreement in eligible[:per_event]:
                if self.budget.room(JobItem) < len(agreement.prices):
                    break
                if not self.budget.take(Job):
                    break
                jobs.append(self._snow_job(event, agreement, event is latest))
        self.db.flush()
        return jobs

    def _snow_job(self, event: SnowEvent, agreement: Agreement, current: bool) -> Job:
        when = event.started_at + timedelta(hours=self.rng.uniform(2, 10))
        status = JobStatus.completed
        if current:
            status = self.rng.choice(
                [JobStatus.completed] * 3 + [JobStatus.in_progress, JobStatus.scheduled]
            )
        elif self.chance(0.04):
            status = JobStatus.cancelled
        now = datetime.now(LOCAL_TIMEZONE)
        if status == JobStatus.in_progress:
            when = now - timedelta(minutes=self.rng.randint(5, 50))
        if status == JobStatus.scheduled:
            when = now + timedelta(hours=self.rng.uniform(1, 6))
        minutes = agreement.property.estimated_service_minutes or 30
        # Measured on site: close to the storm total, never below the activation
        # depth (the crew would not have gone).
        depth = max(
            agreement.activation_depth_in or Decimal("0.5"),
            (event.snowfall_in + Decimal(str(self.rng.uniform(-1.5, 1.5)))).quantize(
                Decimal("0.1")
            ),
        )
        on_site = status in (JobStatus.completed, JobStatus.in_progress)
        salted = any(
            p.service_id == self.services["Salting"].id for p in agreement.prices
        )
        job = Job(
            job_type=JobType.snow,
            property=agreement.property,
            agreement=agreement,
            snow=JobSnowDetails(
                snow_event=event,
                measured_depth_in=depth if on_site else None,
                visit_number=1,
                salt_lbs=(
                    Decimal(self.rng.randrange(50, 400, 25))
                    if on_site and salted
                    else None
                ),
                ice_present=self.chance(0.3) if on_site else None,
            ),
            status=status,
            scheduled_at=when,
            started_at=when
            if status in (JobStatus.completed, JobStatus.in_progress)
            else None,
            completed_at=(
                when + timedelta(minutes=minutes)
                if status == JobStatus.completed
                else None
            ),
            work_notes=(
                self.rng.choice(WORK_NOTES) if status == JobStatus.completed else None
            ),
            internal_notes=(
                "Customer away; nobody home." if status == JobStatus.cancelled else None
            ),
            created_at=event.started_at,
        )
        self.db.add(job)
        if job.measured_depth_in is not None:
            for price in agreement.prices:
                self._priced_item(job, agreement, price.service_id, Decimal(1))
        return job

    def _priced_item(
        self, job: Job, agreement: Agreement, service_id: int, quantity: Decimal
    ) -> None:
        if not self.budget.take(JobItem):
            return
        on = (job.started_at or job.scheduled_at).date()
        try:
            price = price_service(agreement, service_id, on, job.measured_depth_in)
        except PricingError:
            self.budget.counts[JobItem] -= 1
            return
        service = self.db.get(Service, service_id)
        job.items.append(
            JobItem(
                service_id=service_id,
                description=service.name,
                billing_unit=price.price.billing_unit,
                quantity=quantity,
                unit_price=price.unit_price,
                pricing_note=price.note,
            )
        )

    def add_project_jobs(self) -> list[Job]:
        """Hardscape and land work, one visit per agreement."""
        jobs = []
        for agreement in self.agreements:
            if agreement.billing_method != BillingMethod.on_completion:
                continue
            if not self.budget.take(Job):
                break
            done = agreement.status == AgreementStatus.ended
            start = local_dt(agreement.start_date, 7, 30)
            title, job_type = self.project_of[agreement]
            job = Job(
                job_type=job_type,
                property=agreement.property,
                agreement=agreement,
                status=JobStatus.completed if done else JobStatus.scheduled,
                scheduled_at=start,
                started_at=start if done else None,
                completed_at=local_dt(agreement.end_date, 16) if done else None,
                work_notes=(
                    "Finished and cleaned up the site. Customer walked it with us."
                    if done
                    else None
                ),
                created_at=agreement.created_at,
            )
            self._add_details(job, title)
            self.db.add(job)
            if done:
                for price in agreement.prices:
                    qi = next(
                        i
                        for i in self.quote_of[agreement].items
                        if i.service_id == price.service_id
                    )
                    self._priced_item(job, agreement, price.service_id, qi.quantity)
            jobs.append(job)
        self.db.flush()
        return jobs

    def _add_details(self, job: Job, title: str) -> None:
        """The type-specific details of an excavation or retaining wall job."""
        rng = self.rng
        if job.job_type == JobType.excavation:
            length = Decimal(rng.randrange(12, 60, 2))
            width = Decimal(rng.randrange(8, 30, 2))
            depth = Decimal(rng.choice(["1.5", "2", "3", "4", "6"]))
            yards = (length * width * depth / 27).quantize(CENTS)
            job.excavation = JobExcavationDetails(
                purpose=rng.choice(EXCAVATION_PURPOSES[title]),
                # Made-up ticket number in the style of a Dig Safe ticket.
                dig_safe_ticket=f"{job.scheduled_at:%Y%m}{rng.randint(10000, 99999)}",
                length_ft=length,
                width_ft=width,
                depth_ft=depth,
                volume_cu_yd=yards,
                soil_type=rng.choice(list(SoilType)),
                haul_off_loads=max(1, int(yards / 10)),
            )
        elif job.job_type == JobType.retaining_wall:
            length = Decimal(rng.randrange(16, 120, 4))
            height = Decimal(rng.choice(["2", "2.5", "3", "4", "5", "6"]))
            material = rng.choice(
                [WallMaterial.segmental_block] * 3
                + [WallMaterial.natural_stone, WallMaterial.boulder]
            )
            block = material == WallMaterial.segmental_block
            job.retaining_wall = JobRetainingWallDetails(
                length_ft=length,
                height_ft=height,
                material=material,
                block_product=rng.choice(WALL_BLOCKS) if block else None,
                # About 1.5 blocks per square foot of wall face.
                block_count=int(length * height * Decimal("1.5")) if block else None,
                has_cap=block and rng.random() < 0.8,
                has_drain_pipe=True,
                # Taller walls need geogrid and a stamped design.
                geogrid_layers=int(height // 2) if height >= 4 else 0,
                engineered=height >= 5,
            )

    def add_callbacks(self, jobs: list[Job]) -> None:
        done = [
            j
            for j in jobs
            if j.status == JobStatus.completed and j.job_type == JobType.snow
        ]
        for job in self.rng.sample(done, min(len(done), 12)):
            if not self.budget.take(JobCallback):
                break
            recent = job.completed_at > datetime.now(LOCAL_TIMEZONE) - timedelta(days=3)
            job.callbacks.append(
                JobCallback(
                    reason=self.rng.choice(CALLBACK_REASONS),
                    scheduled_for=job.completed_at + timedelta(hours=4),
                    completed_at=(
                        None
                        if recent and self.chance(0.7)
                        else job.completed_at + timedelta(hours=5)
                    ),
                )
            )
        self.db.flush()

    def add_invoices(self, jobs: list[Job]) -> None:
        """One invoice per property per month of finished work. The newest storm's
        work is left unbilled so there is something ready to invoice."""
        cutoff = self.today - timedelta(days=3)
        groups: dict[tuple, list[Job]] = defaultdict(list)
        for job in jobs:
            if job.status != JobStatus.completed or not job.items:
                continue
            finished = job.completed_at.date()
            if finished > cutoff:
                continue
            groups[(job.property.id, finished.year, finished.month)].append(job)

        for (_, year, month), group in sorted(groups.items(), key=lambda g: g[0][1:]):
            lines = [(job, item) for job in group for item in job.items]
            if not (
                self.budget.room(Invoice) >= 1
                and self.budget.room(InvoiceItem) >= len(lines)
            ):
                continue
            self.budget.take(Invoice)
            self.budget.take(InvoiceItem, len(lines))
            prop = group[0].property
            customer = prop.customer
            last_work = max(j.completed_at.date() for j in group)
            month_end = (date(year, month, 28) + timedelta(days=4)).replace(
                day=1
            ) - timedelta(days=1)
            issued = min(month_end + timedelta(days=1), self.today)
            if issued <= last_work:
                issued = last_work
            draft = issued >= self.today - timedelta(days=5) and self.chance(0.5)
            void = not draft and self.chance(0.03)
            invoice = Invoice(
                customer=customer,
                property=prop,
                state=(
                    InvoiceState.draft
                    if draft
                    else InvoiceState.void
                    if void
                    else InvoiceState.issued
                ),
                issued_on=None if draft else issued,
                due_on=(
                    None
                    if draft
                    else issued
                    + timedelta(days=BILLING_TERMS_DAYS[customer.billing_terms])
                ),
                voided_at=local_dt(issued, 14) if void else None,
                notes="Issued in error" if void else None,
                created_at=local_dt(issued, 8),
            )
            total = Decimal("0.00")
            for job, item in lines:
                invoice.items.append(
                    InvoiceItem(
                        job_id=job.id,
                        job_item_id=item.id,
                        service_id=item.service_id,
                        description=(f"{item.description} - {job.completed_at:%b %-d}"),
                        quantity=item.quantity,
                        unit_price=item.unit_price,
                    )
                )
                total += money(item.quantity * item.unit_price)
            self.db.add(invoice)
            if invoice.state == InvoiceState.issued and total > 0:
                self._payments(invoice, total)
        self.db.flush()

    def _payments(self, invoice: Invoice, total: Decimal) -> None:
        age = (self.today - invoice.issued_on).days
        # Older invoices are mostly paid; some stay unpaid to show overdue ones.
        roll = self.rng.random()
        if age < 10:
            paid_share = Decimal(0) if roll < 0.7 else Decimal(1)
        elif roll < 0.75:
            paid_share = Decimal(1)
        elif roll < 0.88:
            paid_share = Decimal("0.5")
        else:
            paid_share = Decimal(0)
        amount = money(total * paid_share)
        if amount <= 0:
            return
        split = amount == total and total > 200 and self.chance(0.25)
        parts = [money(amount / 2), amount - money(amount / 2)] if split else [amount]
        received = invoice.issued_on
        for part in parts:
            if not self.budget.take(Payment):
                return
            received = min(
                received + timedelta(days=self.rng.randint(2, 25)), self.today
            )
            method = self.rng.choice(list(PaymentMethod))
            invoice.payments.append(
                Payment(
                    amount=part,
                    received_on=received,
                    method=method,
                    reference=(
                        f"Check {self.rng.randint(1000, 9999)}"
                        if method == PaymentMethod.check
                        else None
                    ),
                    created_at=local_dt(received, 11),
                )
            )

    def add_activities(self, customers: list[Customer]) -> None:
        for customer in self.rng.sample(customers, len(customers)):
            for _ in range(self.rng.choice([1, 1, 2, 3])):
                if not self.budget.take(Activity):
                    self.db.flush()
                    return
                kind = self.rng.choice(list(ActivityType))
                when = max(customer.first_contacted_on, self.days_ago(0, 200))
                prop = customer.properties[0] if customer.properties else None
                self.db.add(
                    Activity(
                        customer=customer,
                        property_id=prop.id if prop and self.chance(0.5) else None,
                        activity_type=kind,
                        occurred_at=local_dt(
                            when,
                            self.rng.randint(8, 18),
                            self.rng.choice([0, 15, 30, 45]),
                        ),
                        description=self.rng.choice(ACTIVITY_NOTES[kind]),
                        follow_up_on=(
                            self.today + timedelta(days=self.rng.randint(1, 14))
                            if kind == ActivityType.follow_up
                            else None
                        ),
                        created_by=self.rng.choice(self.staff) if self.staff else None,
                    )
                )
        self.db.flush()

    def add_photos(self, properties: list[Property], jobs: list[Job]) -> None:
        if not self.photos:
            return
        done = [j for j in jobs if j.status == JobStatus.completed]
        sites = self.rng.sample(properties, min(15, len(properties)))
        picks = [(p, None) for p in sites]
        picks += [(j.property, j) for j in self.rng.sample(done, min(15, len(done)))]
        for prop, job in picks:
            if not self.budget.take(PropertyPhoto):
                break
            category = (
                self.rng.choice(
                    [PhotoCategory.before_service, PhotoCategory.after_service]
                )
                if job
                else self.rng.choice(
                    [PhotoCategory.general, PhotoCategory.hazard, PhotoCategory.general]
                )
            )
            data = placeholder_jpeg(
                self.rng,
                f"{prop.street}, {prop.city}",
                category.value.replace("_", " "),
            )
            folder = storage.PHOTO_DIR / f"property-{prop.id}"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{uuid.uuid4().hex}.jpg"
            path.write_bytes(data)
            taken = (
                job.completed_at
                if job
                else local_dt(self.days_ago(1, 300), self.rng.randint(9, 16))
            )
            self.db.add(
                PropertyPhoto(
                    property=prop,
                    job_id=job.id if job else None,
                    category=category,
                    caption=(
                        "Hazard: " + (prop.hazards or "see notes")
                        if category == PhotoCategory.hazard
                        else f"{prop.name} - {category.value.replace('_', ' ')}"
                    )[:200],
                    file_path=path.relative_to(storage.PHOTO_DIR).as_posix(),
                    original_filename=f"IMG_{self.rng.randint(1000, 9999)}.jpg",
                    content_type="image/jpeg",
                    size_bytes=len(data),
                    taken_at=taken,
                    uploaded_by=self.rng.choice(self.staff) if self.staff else None,
                )
            )
        self.db.flush()

    def fix_statuses(self, customers: list[Customer]) -> None:
        """A customer whose quote didn't fit in the budget becomes a lead, so the
        status always matches the data."""
        for customer in customers:
            if customer not in self.quoted_customers and customer.status in (
                CustomerStatus.quoted,
                CustomerStatus.active,
                CustomerStatus.inactive,
                CustomerStatus.lost,
            ):
                customer.status = CustomerStatus.lead
                customer.follow_up_on = self.today + timedelta(days=7)
        self.db.flush()


def placeholder_jpeg(rng: random.Random, title: str, label: str) -> bytes:
    """A small, plain picture: a sky, a snowy ground and a caption."""
    width, height = 640, 480
    img = Image.new("RGB", (width, height), (176, 196, 222))
    draw = ImageDraw.Draw(img)
    ground = rng.randint(250, 330)
    draw.rectangle((0, ground, width, height), fill=(236, 240, 244))
    # A house or building outline.
    left = rng.randint(60, 300)
    w, h = rng.randint(160, 260), rng.randint(110, 170)
    draw.rectangle(
        (left, ground - h, left + w, ground),
        fill=rng.choice([(139, 69, 19), (110, 110, 110), (178, 34, 34)]),
    )
    draw.polygon(
        [
            (left - 10, ground - h),
            (left + w + 10, ground - h),
            (left + w // 2, ground - h - 60),
        ],
        fill=(70, 70, 70),
    )
    draw.rectangle((0, height - 56, width, height), fill=(30, 30, 30))
    draw.text((14, height - 48), f"DEMO PHOTO - {label}", fill=(255, 255, 255))
    draw.text((14, height - 28), title, fill=(220, 220, 220))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=70)
    return out.getvalue()


def seed(
    db: Session,
    customers: int = DEFAULT_CUSTOMERS,
    random_seed: int | None = None,
    photos: bool = True,
) -> dict[str, int]:
    """Add demo data to an empty CRM. Returns the row count of each table."""
    if not 1 <= customers <= MAX_ROWS:
        raise SeedError(f"customers must be between 1 and {MAX_ROWS}")
    if db.scalar(select(func.count()).select_from(Customer)):
        raise SeedError(
            "The CRM already has customers. Demo data only goes into an empty "
            "database, so it never mixes with real records."
        )
    rng = random.Random(random_seed)
    fake = Faker("en_US")
    # Faker has its own random generator; seed it from ours so one number
    # repeats everything.
    fake.seed_instance(rng.getrandbits(64))
    gen = Generator(db, rng, fake, photos)
    gen.add_staff()
    gen.add_services()
    people = gen.add_customers(customers)
    gen.add_contacts(people)
    properties = gen.add_properties(people)
    gen.add_quotes_and_agreements(properties)
    events = gen.add_snow_events()
    jobs = gen.add_snow_jobs(events) + gen.add_project_jobs()
    gen.add_callbacks(jobs)
    gen.add_invoices(jobs)
    gen.add_activities(people)
    gen.add_photos(properties, jobs)
    gen.fix_statuses(people)
    db.flush()
    return {
        model.__tablename__: db.scalar(select(func.count()).select_from(model))
        for model in (
            User,
            Customer,
            CustomerContact,
            Activity,
            Property,
            PropertyPhoto,
            Service,
            Quote,
            QuoteItem,
            QuoteItemTier,
            Agreement,
            AgreementPrice,
            AgreementPriceTier,
            SnowEvent,
            Job,
            JobSnowDetails,
            JobExcavationDetails,
            JobRetainingWallDetails,
            JobItem,
            JobCallback,
            Invoice,
            InvoiceItem,
            Payment,
        )
    }
