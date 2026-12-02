# KDMC Healthcare local demo

This checkpoint implements synthetic workflows for pharmacy inventory and distribution, administrative procurement approvals, and vendor order fulfillment. Use a dedicated development database with synthetic records. Production settings fail closed.

## Open the demo

On a computer with Docker Desktop or Docker Engine and Compose, open a terminal in this folder and run:

```sh
python3 scripts/init_env.py
KDMC_DEMO=1 docker compose build
KDMC_DEMO=1 docker compose up -d db
KDMC_DEMO=1 docker compose run --rm backend python manage.py migrate
KDMC_DEMO=1 docker compose run --rm backend python manage.py seed_demo
KDMC_DEMO=1 docker compose up -d backend frontend expiry
```

Enter the shared demo password when the seed command prompts for it. All 47 demo accounts use the supplied password. Seeding a second time preserves existing demo passwords, disabled accounts, opening movements, and operational data. The seed command is for a fresh, dedicated demo database. If the database predates the custom employee identity migration, review its migration history first.

Open [KDMC Healthcare](http://localhost:5173). Sign in with a demo employee ID. The browser uses the same origin for API calls. Services exposed to the host bind to loopback. Stop the local demo with `docker compose down` to preserve the database volume.

## Demo sign-in IDs

| Positions | Employee IDs |
|---|---|
| Central Drug Store pharmacist | `DEMO-CDS` |
| Regional store pharmacists | `DEMO-KALYAN-DS`, `DEMO-DOMBIVALI-DS` |
| UPHC in-charges | `DEMO-KUPHC`, `DEMO-DUPHC` |
| RPHC in-charges | `DEMO-KRPHC`, `DEMO-DRPHC` |
| HWC in-charges | `DEMO-KHWC`, `DEMO-DHWC` |
| Added centres and HWCs | Prefix the facility code shown in Administration with `DEMO-`, for example `DEMO-KUPHC02` or `DEMO-DRPHC06-HWC1`. |
| Approval order | `DEMO-CHIEF` → `DEMO-MO` → `DEMO-MOH` → `DEMO-DEPUTY` → `DEMO-JOINT` → `DEMO-COMMISSIONER` |
| System administration and audit | `DEMO-ADMIN`, `DEMO-AUDITOR` |
| Synthetic suppliers | `DEMO-VENDOR-1`, `DEMO-VENDOR-2`, `DEMO-VENDOR-3` |

## Walk through the three workflows

1. **Pharmacy, warehouse and distribution.** Sign in as `DEMO-KUPHC`, open Pharmacy, select Demo Patient One, and dispense an available medicine at ₹0.00. Submit a stock request there. Sign in as `DEMO-KALYAN-DS` to approve it, reserve an eligible batch, and dispatch it. Sign back in as `DEMO-KUPHC` to verify quantities. A discrepancy or partial receipt requires remarks. The initial ledger, balances, and alert entries include synthetic opening data.
2. **Tender and approval.** Sign in as `DEMO-CDS` and record a synthetic notice. To test a completed notice immediately, use an opening date at least seven days before today's India business date and set the close date to today. Record one bid for each demo vendor, qualify the bids, and recommend the unique lowest eligible bid. Each of the six officer accounts can act at its assigned step. Officer returns require a new dated revision.
3. **Purchase order and delivery.** Following final authorization, sign in as `DEMO-CDS` to issue the order. Sign in as the selected vendor to submit a challan and batch details. Sign in as `DEMO-CDS` to verify the delivery. Accepted quantities post to available stock and held quantities post to quarantine. Unaccepted units remain open for replacement. An open notice accepts a vendor's own quote until its closing business date.

Stock moves and login/logout events are recorded. Near-expiry alerts route to the holder and immediate parent. Stock held at CDS stays in the CDS inbox without an additional supervisor copy. The demo expiry service scans every five minutes. To refresh immediately, use `KDMC_DEMO=1 docker compose exec backend python manage.py scan_expiry` to refresh existing batches for the current business date. The browser polls the stored inbox while connected.

## Checks

```sh
docker compose run --rm backend python manage.py check
docker compose run --rm backend python manage.py makemigrations --check --dry-run
docker compose run --rm backend python manage.py test apps
(cd backend && python3 -m unittest discover -s tests -v)
(cd frontend && npm ci && npm run build)
```

Tests create a separate PostgreSQL test database. `/healthz/` checks liveness. `/readyz/` requires a reachable database with its migrations applied.

See [implementation status](docs/implementation-status.md) for test evidence, remaining requirements and release gates. See [decision log](docs/decision-log.md) for the confirmed demo scope and open KDMC policy decisions.
The earlier [system blueprint](docs/baseline/KDMC_System_Blueprint_v0.1.pdf) informed the hierarchy and navigation. The later [business requirements](docs/business-requirements.md) govern the pharmacy and approval flows.

The optional `scripts/browser_smoke.py` test targets a running, freshly seeded demo. Install Playwright and Chromium in a local test environment, supply the demo password through `KDMC_DEMO_PASSWORD`, and run the script with Python. It posts one synthetic dispense. Set `KDMC_DEMO_URL` if the app uses a port other than 5173.

## Finding stock and dispensing records

- Choose a holding facility and leave medicine blank to review all stock there. The facility choices follow the user's location grants.
- Enter an exact medicine code and leave the facility set to All authorized facilities to see which allowed facilities hold it. Results retain batch, expiry, bucket and quantity in the recorded unit.
- Combine a facility or medicine search with a stock bucket and inclusive expiry dates to review expiry exposure or quarantined stock.
- The pharmacy patient directory searches locally authorized patients by name, demo identity, contact, or exact internal ID. Dispense History filters that facility's records by patient name or demo identity and India business-date range.

The Inventory screen applies filters on PostgreSQL before returning 50 stock rows at a time. Sample tests cover scope and matching; performance at 10,000–40,000 medicines has not been benchmarked. Before rollout, profile exact lookups and broad text search against realistic batch and facility counts, and tune indexes and catalog lookups based on those plans.

## Command report

CDS and the six approval positions can open **Insights dashboard**. The table shows recorded patient dispensing by medicine and facility for the selected India business dates, compared with the preceding period of equal length. On-hand stock, usable stock, expired stock and stock expiring within 30 days are current snapshots. Transit is excluded from on hand. Medicine units remain separate, and the dashboard charts medicine–facility counts by default. Filtering to one medicine also enables charts in that medicine’s units. Click a regional legend or a facility bar to drill down, or switch the chart from dispensing to expired stock. CSV exports include all matching rows and the date definitions.

Review flags identify expired and near-expiry stock, clinical sites with on-hand usable stock and no dispensing in the selected period, a doubling of dispensing with an increase of at least 10 units, and recent dispensing with no usable stock. These flags reflect the recorded ledger and are intended for follow-up. Production-scale reporting has not been benchmarked.

### Pharmacy receipts and returns

From **Pharmacy → Dispense history**, open **Receipt** for a printable copy with the facility, date, transaction reference, items, quantities and ₹0.00 charge. The printed copy excludes patient identifying fields. Use **Record return** only when every listed item was physically received at the dispensing facility. The required reason and linked return are recorded, the original dispense remains in history, and returned stock enters quarantine. Partial returns and quarantine release are separate workflow decisions.

### Bid tracking and demo patients

Suppliers can open **My bid dashboard** in the vendor workspace to search their own bids across current submissions, review, past revisions and completed decisions. CDS and senior approval positions can use **Bid oversight** in Procurement. The register reflects the same tender revisions, approvals and award decisions as the operational tender screen. Before bidding closes, the live bid register is available to CDS staff. A completed bid indicates a final procurement decision or issued purchase order; delivery progress appears separately under purchase orders.

In Pharmacy, **Use sample details** fills in synthetic patient values supported by the local registration form.

### Stock requests with a shortage

In **Stock requests**, the supplying facility can review its own usable stock before approving. Approval from the demo interface immediately reserves the approved quantity from one eligible batch. For a shortage, approve a smaller amount with a reason, or use **Replenish** to send a linked request to the direct parent or a direct child. The child option shows usable stock reported at that site. The donor must still approve and dispatch its own stock.

In **Distribution**, dispatch moves reserved stock to transit. The destination confirms receipt and separates accepted units from quarantined units. An approved shipment can be received in installments. If it covered less than the requested quantity, the register shows **Partially fulfilled**, and the requester can send a linked **Request balance** for the outstanding quantity. Single-batch approval and direct parent/child routing are the current demo rules.
