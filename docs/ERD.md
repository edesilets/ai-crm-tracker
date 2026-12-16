# Database ERD

Generated from the SQLAlchemy models (`services/crm/app/models/`,
`services/tracking/app/models.py`). Each table shows its keys and main fields; see the
models for every column. `PK` = primary key, `FK` = foreign key, `UK` = unique.

Images of the same diagrams: [erd-crm.png](erd-crm.png), [erd-tracking.png](erd-tracking.png).

Crow's-foot notation: `||` exactly one, `o|` zero or one, `o{` zero or many.

## CRM database (`crm`)

```mermaid
erDiagram
    %% ---------- people and logins ----------
    users ||--o{ api_tokens : "logs in with"
    users |o--o{ activities : "recorded"
    users |o--o{ property_photos : "uploaded"

    %% ---------- customers ----------
    customers ||--o{ customer_contacts : "has"
    customers ||--o{ properties : "owns"
    customers ||--o{ activities : "history"
    customers ||--o{ invoices : "is billed"

    %% ---------- properties ----------
    properties |o--o{ activities : "about"
    properties ||--o{ property_photos : "has"
    properties ||--o{ quotes : "quoted for"
    properties ||--o{ agreements : "covered by"
    properties ||--o{ jobs : "serviced by"
    properties |o--o{ invoices : "billed for"

    %% ---------- pricing ----------
    quotes ||--o{ quote_items : "lists"
    quote_items ||--o{ quote_item_tiers : "snowfall tiers"
    quotes |o--o| agreements : "accepted into"
    agreements ||--o{ agreement_prices : "prices over time"
    agreement_prices ||--o{ agreement_price_tiers : "snowfall tiers"
    services ||--o{ quote_items : "quoted as"
    services ||--o{ agreement_prices : "priced as"

    %% ---------- work ----------
    agreements |o--o{ jobs : "priced by"
    jobs ||--o| job_snow_details : "snow type"
    jobs ||--o| job_excavation_details : "excavation type"
    jobs ||--o| job_retaining_wall_details : "retaining wall type"
    snow_events |o--o{ job_snow_details : "storm of"
    jobs ||--o{ job_items : "services performed"
    jobs ||--o{ job_callbacks : "return visits"
    jobs |o--o{ property_photos : "photos of"
    services ||--o{ job_items : "performed as"

    %% ---------- billing ----------
    invoices ||--o{ invoice_items : "lines"
    invoices ||--o{ payments : "paid by"
    jobs |o--o{ invoice_items : "billed on"
    job_items |o--o{ invoice_items : "billed as"
    services |o--o{ invoice_items : "for"

    users {
        int id PK
        string email UK
        string full_name
        string password_hash "scrypt"
        bool is_admin
        bool is_active
    }
    api_tokens {
        int id PK
        int user_id FK
        string token_hash UK "SHA-256 of the token"
        datetime expires_at
        datetime revoked_at
    }
    customers {
        int id PK
        string first_name
        string last_name
        string company_name
        string customer_type "residential, commercial"
        string status "lead, quoted, active, inactive, lost"
        string preferred_contact_method
        string lead_source
        date follow_up_on
        string billing_terms
        decimal unpaid_balance "calculated"
        bool has_open_work "calculated"
    }
    customer_contacts {
        int id PK
        int customer_id FK
        string kind "phone, email, other"
        string value
        bool is_primary "one per kind"
    }
    activities {
        int id PK
        int customer_id FK
        int property_id FK "optional"
        int created_by_id FK
        string activity_type
        datetime occurred_at
        date follow_up_on
    }
    properties {
        int id PK
        int customer_id FK
        string address_key UK "normalized address"
        string name
        string street
        string street2
        string city
        string state
        string postal_code
        float latitude "required"
        float longitude "required"
        string property_type
        string driveway_surface
        string service_difficulty
        string status "active, inactive"
    }
    property_photos {
        int id PK
        int property_id FK
        int job_id FK "optional"
        int uploaded_by_id FK
        string category
        string file_path UK "under data/photos"
        string original_filename
        datetime taken_at
    }
    services {
        int id PK
        string name UK
        string category
        string billing_unit
        decimal default_rate
        bool is_active
    }
    quotes {
        int id PK
        int property_id FK
        string title
        string status "draft, sent, accepted, declined, expired, withdrawn"
        date issued_on
        date expires_on
        date accepted_on
    }
    quote_items {
        int id PK
        int quote_id FK
        int service_id FK
        decimal quantity
        decimal unit_price "null when tiered"
        decimal activation_depth_in
        decimal line_total "generated"
    }
    quote_item_tiers {
        int id PK
        int quote_item_id FK
        decimal min_depth_in
        decimal max_depth_in
        decimal rate
    }
    agreements {
        int id PK
        int property_id FK
        int quote_id FK, UK "optional"
        string status "pending, active, paused, ended, cancelled"
        date start_date
        date end_date
        decimal activation_depth_in
        string billing_method
    }
    agreement_prices {
        int id PK
        int agreement_id FK
        int service_id FK
        decimal rate "null when tiered"
        date effective_from
        date effective_to "null = current"
    }
    agreement_price_tiers {
        int id PK
        int agreement_price_id FK
        decimal min_depth_in
        decimal max_depth_in
        decimal rate
    }
    snow_events {
        int id PK
        string name
        datetime started_at
        datetime ended_at
        decimal snowfall_in
    }
    jobs {
        int id PK
        string job_type "snow, excavation, retaining_wall, hardscape, ..."
        int property_id FK
        int agreement_id FK "optional"
        string status "scheduled, in_progress, completed, cancelled"
        datetime scheduled_at
        datetime completed_at
    }
    job_snow_details {
        int job_id PK,FK
        int snow_event_id FK "optional"
        decimal measured_depth_in
        int visit_number
        decimal salt_lbs
        bool ice_present
    }
    job_excavation_details {
        int job_id PK,FK
        string dig_safe_ticket
        decimal length_ft
        decimal width_ft
        decimal depth_ft
        decimal volume_cu_yd
        string soil_type
        int haul_off_loads
    }
    job_retaining_wall_details {
        int job_id PK,FK
        decimal length_ft
        decimal height_ft
        string material
        string block_product
        int block_count
        int geogrid_layers
    }
    job_items {
        int id PK
        int job_id FK
        int service_id FK
        decimal quantity
        decimal unit_price
        decimal line_total "generated"
    }
    job_callbacks {
        int id PK
        int job_id FK
        string reason
        datetime scheduled_for
        datetime completed_at "null = outstanding"
    }
    invoices {
        int id PK
        string invoice_number UK "INV-1001, ..."
        int customer_id FK
        int property_id FK "optional"
        string state "draft, issued, void"
        string status "calculated, adds paid, partially_paid, overdue"
        date issued_on
        date due_on
    }
    invoice_items {
        int id PK
        int invoice_id FK
        int job_id FK "optional"
        int job_item_id FK "optional"
        int service_id FK "optional"
        decimal quantity
        decimal unit_price
        decimal line_total "generated"
    }
    payments {
        int id PK
        int invoice_id FK
        decimal amount
        date received_on
        string method "cash, check, card, ach, venmo, zelle, other"
        string reference
    }
```

## Tracking database (`tracking`)

```mermaid
erDiagram
    vehicles ||--o{ trips : "drives"
    vehicles ||--o{ location_pings : "reports"
    trips |o--o{ location_pings : "route"

    vehicles {
        int id PK
        string name
        string license_plate UK
        bool is_active
    }
    trips {
        int id PK
        int vehicle_id FK
        int job_id "CRM jobs.id"
        int property_id "CRM properties.id"
        int customer_id "CRM customers.id"
        string dest_city "copied from the CRM"
        float dest_latitude
        float dest_longitude
        string status "planned, en_route, arrived, cancelled"
    }
    location_pings {
        bigint id PK
        int vehicle_id FK
        int trip_id FK "optional"
        float latitude
        float longitude
        float speed_kph
        datetime recorded_at
    }
```

## Notes

- **Customers and properties:** a customer has no properties, one, or many; each
  property belongs to exactly one customer. Customers are never deleted (a database
  trigger refuses it), so set the status to `inactive` or `lost` instead.
- **One property per address:** `properties.address_key` is the street, unit, city, state
  and ZIP normalized for case, punctuation, spacing, common abbreviations and ZIP+4, and
  it is unique. Every property has `latitude` and `longitude` for route planning.
- **Across the two databases** there are no foreign keys. `trips.job_id`, `property_id`
  and `customer_id` hold CRM IDs, which the tracking app checks through the CRM API when a
  trip is created. The job site address is copied onto the trip.
- **Customers reach quotes, agreements and jobs through their properties.** The API
  shows `customer_id` on those records, but it's calculated from the property, not stored.
- **Calculated values** (`customers.unpaid_balance`, `customers.has_open_work`,
  `invoices.status`, invoice totals) are worked out by the database on every read and
  aren't stored. `line_total` columns are generated columns (quantity × unit price).
- **One agreement per quote:** `agreements.quote_id` is unique, and agreements can also
  be created without a quote.
- **Price history:** an agreement keeps every past price. The current one has
  `effective_to` empty.
