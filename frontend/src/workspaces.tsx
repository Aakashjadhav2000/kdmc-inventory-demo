import { useEffect, useState } from 'react';
import { day, dateTime, type Posting, type Location } from './api';
import { Feedback, fields, Medicines, type Medicine, Status, Table, useRead, useSubmit } from './components';

type Stock = {
  id: number; location: string; location_id: string; code: string; item: string; strength: string;
  batch: string; batch_id: string; manufacturer: string; expires_on: string; unit: string;
  bucket: string; quantity: number; usable: boolean;
};
type InventoryData = { rows: Stock[]; medicines: Medicine[] };

export function Inventory({ refresh, locations }: {refresh: number; locations: Location[]}) {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [medicineCode, setMedicineCode] = useState('');
  const [facility, setFacility] = useState('');
  const [suggesting, setSuggesting] = useState(false);
  const [lookup, setLookup] = useState('');
  const term = search.trim();
  useEffect(() => {
    const timer = window.setTimeout(() => setLookup(term), 250);
    return () => window.clearTimeout(timer);
  }, [term]);
  const showSuggestions = suggesting && term.length >= 2;
  const matches = useRead<{ suggestions: Pick<Medicine, 'code' | 'name' | 'strength'>[] }>(
    showSuggestions && lookup === term
      ? 'inventory/?' + new URLSearchParams({ suggest: '1', q: lookup, location: facility })
      : null, refresh,
  );
  const suggestions = matches.data?.suggestions ?? [];

  const params = new URLSearchParams({ ...filters, page: String(page) });
  const { data, error } = useRead<{ rows: Stock[]; has_next: boolean }>('inventory/?' + params, refresh);
  const rows = data?.rows ?? [];
  return <>
    <form className="panel" onSubmit={event => { setFilters(fields(event)); setPage(1); setSuggesting(false); }}>
      <div className="form-grid">
        <label>Facility<select name="location" value={facility} onChange={event => setFacility(event.target.value)}><option value="">All authorized facilities</option>
          {locations.map(location => <option key={location.id} value={location.id}>{location.name} · {location.code}</option>)}
        </select></label>
        <div className="stock-search" onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) setSuggesting(false);
        }} onKeyDown={event => {
          if (event.key === 'Escape') setSuggesting(false);
        }}>
          <label>Search stock<input name="q" type="search" maxLength={100}
            value={search} autoComplete="off" onFocus={() => setSuggesting(true)} onChange={event => {
              setSearch(event.target.value); setMedicineCode(''); setSuggesting(true);
            }} placeholder="Medicine, batch, manufacturer or barcode" /></label>
          {showSuggestions && <ul className="search-suggestions" aria-label="Matching medicines">
            {suggestions.length === 0 && <li className="suggestion-message" role="status">
              {matches.error ? 'Suggestions unavailable.' : matches.data ? 'No matching medicines.' : 'Searching…'}
            </li>}
            {suggestions.map(item => <li key={item.code}><button type="button" onClick={event => {
              const form = event.currentTarget.form;
              if (!form) return;
              const current = Object.fromEntries(new FormData(form)) as Record<string, string>;
              setSearch(''); setMedicineCode(item.code); setSuggesting(false);
              setFilters({ ...current, q: '', item_code: item.code }); setPage(1);
            }}>{item.name} {item.strength} · {item.code}</button></li>)}
          </ul>}
        </div>
        <label>Exact medicine code<input name="item_code" maxLength={40} value={medicineCode}
          onChange={event => setMedicineCode(event.target.value)} placeholder="e.g. MED-001" /></label>
        <label>Stock status<select name="bucket">
          <option value="">All buckets</option>{['available', 'reserved', 'transit', 'quarantine', 'damaged', 'expired', 'recalled'].map(value =>
            <option key={value} value={value}>{value[0].toUpperCase() + value.slice(1)}</option>)}
        </select></label>
        <label>Expiry from<input name="expires_from" type="date" /></label>
        <label>Expiry through<input name="expires_to" type="date" /></label>
      </div>
      <div className="actions"><button className="primary">Apply filters</button>
        <button type="reset" onClick={() => { setFilters({}); setPage(1); setSearch(''); setMedicineCode(''); setFacility(''); setSuggesting(false); }}>Clear filters</button></div>
    </form>
    <Feedback error={error} />
    <Table columns={['Medicine', 'Batch / manufacturer', 'Holding location', 'Expiry', 'Status', 'Quantity']}
      empty={data ? 'No stock matches these filters.' : 'Loading stock…'} rows={rows.map(row => ({
        id: row.id, cells: [<><strong>{row.item}</strong><small>{row.code} {row.strength}</small></>,
          <>{row.batch}<small>{row.manufacturer}</small></>, row.location, day(row.expires_on),
          <Status value={row.bucket === 'available' && !row.usable ? 'blocked' : row.bucket} />, row.quantity + ' ' + row.unit],
      }))} />
    {data && <div className="actions">
      <button disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
      <span>Page {page}</span>
      <button disabled={!data.has_next} onClick={() => setPage(page + 1)}>Next</button>
    </div>}
  </>;
}

export function Receiving({ posting, refresh, changed }: Props) {
  const { data, error } = useRead<InventoryData>('inventory/', refresh);
  const form = useSubmit(changed);
  return <div className="panel">
    <h2>Supplier receipt</h2>
    <p className="muted">Record the verified batch and the quantities accepted or held at the Central Drug Store.</p>
    <form onSubmit={event => {
      const values = fields(event);
      const { medicine_entry, ...payload } = values;
      void form.submit('receipts/', { ...payload, location: posting.location.id, accepted: Number(values.accepted),
        held: Number(values.held), entry_method: medicine_entry });
    }}>
      <div className="form-grid">
        <Medicines items={data?.medicines ?? []} />
        <label>Challan or external reference<input name="reference" maxLength={120} required /></label>
        <label>Batch / lot<input name="lot" maxLength={80} required /></label>
        <label>Manufacturer<input name="manufacturer" maxLength={120} required /></label>
        <label>Manufacture date<input type="date" name="manufactured_on" required /></label>
        <label>Expiry date<input type="date" name="expires_on" required /></label>
        <label>Accepted quantity<input type="number" name="accepted" min={0} max={10000000} required defaultValue={0} /></label>
        <label>Held quantity<input type="number" name="held" min={0} max={10000000} required defaultValue={0} /></label>
      </div>
      <Feedback error={form.error ?? error} success={form.result && 'Receipt posted · ' + form.result.id} />
      <button className="primary" disabled={form.busy || !data}>{form.busy ? 'Posting…' : 'Post verified receipt'}</button>
    </form>
  </div>;
}

type Props = { posting: Posting; refresh: number; changed: () => void };
type Patient = { id: string; name: string; identity_reference: string };
type Visit = { id: string; patient_id: string; date: string; returned: boolean; items: { balance__batch__medicine__name: string; balance__batch__medicine__unit: string; balance__batch__lot: string; delta: number }[] };
export function Pharmacy({ posting, refresh, changed }: Props) {
  const [search, setSearch] = useState('');
  const [patient, setPatient] = useState<Patient>();
  const [adding, setAdding] = useState(false);
  const [lines, setLines] = useState([1]);
  const location = posting.location.id;
  const patients = useRead<{ rows: Patient[] }>('patients/?location=' + location + '&q=' + encodeURIComponent(search), refresh);
  const stock = useRead<InventoryData>('inventory/?location=' + location, refresh);
  const [visitFilters, setVisitFilters] = useState<Record<string, string>>({});
  const visits = useRead<{ rows: Visit[] }>(
    'dispenses/?' + new URLSearchParams({ ...visitFilters, location }), refresh,
  );
  const registration = useSubmit(changed);
  const [receipt, setReceipt] = useState<Visit>();
  const [returnVisit, setReturnVisit] = useState<Visit>();
  const stockReturn = useSubmit(changed);
  const dispense = useSubmit(changed);
  const eligible = new Set((stock.data?.rows ?? []).filter(row => row.usable).map(row => row.code));
  return <>
    <div className="split">
      <div className="panel">
        <div className="panel-heading"><h2>Patient directory</h2><button onClick={() => setAdding(!adding)}>{adding ? 'Close' : 'Register demo patient'}</button></div>
        {adding && <form onSubmit={async event => {
          const values = fields(event);
          if (await registration.submit('patients/register/', { ...values, location })) { setAdding(false); setSearch(values.name); }
        }}>
          <p className="muted">Use a sample name beginning with Demo, a contact like DEMO-001, and a reference like DEMO-PATIENT-001.</p>
          <button type="button" onClick={event => {
            const form = event.currentTarget.form;
            if (!form) return;
            const digits = String(crypto.getRandomValues(new Uint32Array(1))[0] % 100000000).padStart(8, '0');
            const sample = { name: 'Demo Patient ' + digits, contact: 'DEMO-' + digits,
              identity_reference: 'DEMO-PATIENT-' + digits, exception_reason: '' };
            for (const [key, value] of Object.entries(sample)) {
              const field = form.elements.namedItem(key);
              if (field instanceof HTMLInputElement) field.value = value;
            }
          }}>Use sample details</button>
          <label>Name<input name="name" placeholder="Demo Patient One" required maxLength={120} /></label>
          <label>Demo contact<input name="contact" placeholder="DEMO-001" maxLength={24} /></label>
          <label>Demo identity reference<input name="identity_reference" placeholder="DEMO-PATIENT-001" maxLength={32} /></label>
          <label>Reason if contact or identity is missing<input name="exception_reason" maxLength={160} /></label>
          <Feedback error={registration.error} />
          <button className="primary" disabled={registration.busy}>Register patient</button>
        </form>}
        <label>Find a patient<input type="search" placeholder="Name or demo identity" value={search} onChange={e => setSearch(e.target.value)} /></label>
        <Feedback error={patients.error} />
        <Table columns={['Patient', 'Identity', '']} rows={(patients.data?.rows ?? []).map(row => ({
          id: row.id, cells: [row.name, row.identity_reference || 'Exception', <button onClick={() => setPatient(row)}>Select</button>],
        }))} empty={patients.data ? 'No matching patients at this location.' : 'Loading patients…'} />
      </div>
      <div className="panel">
        <div className="panel-heading"><h2>New dispense</h2><span className="money">₹0.00</span></div>
        {patient ? <p>Selected patient <strong>{patient.name}</strong></p> : <p className="muted">Select a demo patient to begin.</p>}
        <form onSubmit={event => {
          const values = fields(event);
          if (!patient) return;
          void dispense.submit('dispense/', {
            location, patient: patient.id, reference: values.reference,
            entry_method: lines.some(id => values['item' + id + '_entry'] === 'scan') ? 'scan' : 'manual',
            lines: lines.map(id => ({ medicine: values['item' + id], quantity: Number(values['quantity' + id]) })),
          });
        }}>
          {lines.map((id, index) => <div className="dispense-line" key={id}>
            <Medicines items={(stock.data?.medicines ?? []).filter(item => eligible.has(item.code))} name={'item' + id} />
            <label>Quantity in base units<input name={'quantity' + id} type="number" min={1} max={10000000} required /></label>
            {index > 0 && <button type="button" onClick={() => setLines(lines.filter(line => line !== id))}>Remove item</button>}
          </div>)}
          <button type="button" disabled={lines.length >= 30} onClick={() => setLines([...lines, Math.max(...lines) + 1])}>Add medicine</button>
          <label>Prescription reference <span className="muted">(optional)</span><input name="reference" maxLength={80} /></label>
          <p className="muted">Eligible batches are selected by earliest expiry when the transaction posts.</p>
          <Feedback error={dispense.error} success={dispense.result && 'Dispensed free of charge · ' + dispense.result.id} />
          <button className="primary" disabled={!patient || dispense.busy || !eligible.size}>Confirm free dispense</button>
        </form>
      </div>
    </div>
    <div className="panel">
      <h2>Dispense history</h2>
      <form onSubmit={event => setVisitFilters(fields(event))}>
        <div className="form-grid">
          <label>Patient<input name="q" type="search" placeholder="Name or demo identity" maxLength={120} /></label>
          <label>From date<input name="from_date" type="date" /></label>
          <label>Through date<input name="to_date" type="date" /></label>
        </div>
        <div className="actions"><button className="primary">Apply filters</button>
          <button type="reset" onClick={() => setVisitFilters({})}>Clear filters</button></div>
      </form>
      <Feedback error={visits.error} />
      <Table columns={['Transaction', 'Date', 'Medicines', 'Status', 'Actions']} rows={(visits.data?.rows ?? []).map(row => ({
        id: row.id, cells: [<span className="reference">{row.id}</span>, dateTime(row.date),
          row.items.map(item => item.balance__batch__medicine__name + ' · ' + item.balance__batch__lot + ' × ' + -item.delta).join(', '),
          row.returned ? 'Returned to quarantine' : 'Dispensed',
          <div className="actions">
            <button onClick={() => setReceipt(row)}>Receipt</button>
            {!row.returned && <button onClick={() => setReturnVisit(row)}>Record return</button>}
          </div>],
      }))} />
    </div>
    {returnVisit && <section className="panel">
      <h2>Record a full dispensing return</h2>
      <p className="muted">Confirm that every item in transaction {returnVisit.id} was physically received. The items will be placed in quarantine.</p>
      <form onSubmit={async event => {
        const values = fields(event);
        if (await stockReturn.submit('dispenses/' + returnVisit.id + '/return/', { location, reason: values.reason })) {
          setReturnVisit(undefined);
        }
      }}>
        <label>Return reason<input name="reason" required maxLength={240} /></label>
        <Feedback error={stockReturn.error} />
        <div className="actions"><button className="primary" disabled={stockReturn.busy}>Confirm return</button>
          <button type="button" onClick={() => setReturnVisit(undefined)}>Cancel</button></div>
      </form>
    </section>}
    <Feedback success={stockReturn.result && !returnVisit ? 'Return recorded in quarantine.' : undefined} />
    {receipt && <section className="panel dispense-receipt" aria-label="Dispensing receipt">
      <h2>KDMC Healthcare · Dispensing receipt</h2>
      <p>{posting.location.name} · {dateTime(receipt.date)}</p>
      <p>Reference {receipt.id}</p>
      <p>{receipt.returned ? 'Returned to quarantine' : 'Dispensed'} · Amount paid ₹0.00</p>
      <Table columns={['Medicine', 'Batch', 'Quantity']} rows={receipt.items.map((item, index) => ({
        id: index, cells: [item.balance__batch__medicine__name, item.balance__batch__lot,
          -item.delta + ' ' + item.balance__batch__medicine__unit],
      }))} />
      <div className="actions"><button className="primary" onClick={() => window.print()}>Print receipt</button>
        <button onClick={() => setReceipt(undefined)}>Close receipt</button></div>
    </section>}

  </>;
}

type Request = {
  id: string; source_id: string; destination_id: string; source: string; destination: string; item: string; medicine: string;
  unit: string; requested: number; approved: number; received: number; status: string; reason: string; challan: string;
  related_request: string | null;
  replenishments: { id: string; source: string; status: string; requested: number; received: number }[];
  history: { action: string; remarks: string; time: string }[];
};

const actionsFor = (row: Request, location: string, distribution: boolean) => {
  if (row.source_id === location) {
    if (distribution) {
      if (row.status === 'approved') return ['reserve'];
      if (row.status === 'reserved') return ['dispatch', 'release'];
    } else {
      if (row.status === 'submitted') return ['approve', 'replenish', 'reject'];
      if (row.approved < row.requested && ['approved', 'reserved', 'transit', 'partial'].includes(row.status)) return ['replenish'];
    }
  }
  if (row.destination_id === location) {
    if (distribution && ['transit', 'partial'].includes(row.status)) return ['receive'];
    if (!distribution && ['submitted', 'returned', 'approved'].includes(row.status)) return ['cancel'];
    if (!distribution && row.status === 'complete' && row.received < row.requested) return ['request balance'];
  }
  return [];
};

export function Distribution({ posting, refresh, changed, distribution }: Props & {distribution: boolean}) {
  const [selection, setSelection] = useState<{ id: string; action: string }>();
  const form = useSubmit(changed);
  const transition = useSubmit(changed);
  const location = posting.location.id;
  const requests = useRead<{ rows: Request[]; medicines: Medicine[] }>('requests/', refresh);
  const inventory = useRead<InventoryData>(selection?.action === 'reserve' ? 'inventory/?location=' + location : null, refresh);
  const selected = requests.data?.rows.find(row => row.id === selection?.id);
  const action = selection?.action;
  const code = requests.data?.medicines.find(item => item.id === selected?.medicine)?.code;
  const sourcing = useRead<{ own: number; largest_batch: number; options: {
    id: string; name: string; relationship: string; quantity: number | null;
  }[] }>(selected && ['approve', 'replenish'].includes(action ?? '') ?
    'requests/' + selected.id + '/sourcing/?location=' + location : null, refresh);
  const followup = action === 'replenish' || action === 'request balance';
  const shortfall = selected ? selected.requested - (action === 'request balance' ? selected.received : selected.approved) : 0;

  return <>
    {!distribution && posting.location.kind !== 'CDS' && <div className="panel">
      <h2>Request from your parent store</h2>
      <form onSubmit={event => {
        const values = fields(event);
        void form.submit('requests/submit/', { location, medicine: values.medicine, quantity: Number(values.quantity), reason: values.reason });
      }}>
        <div className="form-grid">
          <Medicines items={requests.data?.medicines ?? []} />
          <label>Quantity in base units<input name="quantity" type="number" min={1} max={10000000} required /></label>
          <label>Reason<input name="reason" maxLength={200} required /></label>
        </div>
        <Feedback error={form.error} success={form.result && 'Request submitted to your direct parent.'} />
        <button className="primary" disabled={form.busy}>Submit request</button>
      </form>
    </div>}
    <div className="panel">
      <h2>{distribution ? 'Transfers and receipts' : 'Stock requests'}</h2>
      <Feedback error={requests.error} />
      <Table columns={['Route', 'Medicine', 'Requested / approved / received', 'Status', 'Actions']}
        rows={(requests.data?.rows ?? []).filter(row => !distribution || row.approved > 0).map(row => ({
          id: row.id, cells: [<>{row.source}<small>To {row.destination}</small></>, <>{row.item}<small>{row.reason}</small>
              <small>Request {row.id.slice(0, 8)}{row.related_request && ' · Linked to ' + row.related_request.slice(0, 8)}</small>
              {row.replenishments.map(item => <small key={item.id}>{item.source} · {item.received}/{item.requested} received · <Status value={item.status} /></small>)}</>,
            [row.requested, row.approved, row.received].join(' / ') + ' ' + row.unit, <><Status value={row.status === 'complete' && row.received < row.requested ? 'partially fulfilled' : row.status} />{row.status === 'complete' && row.received < row.requested && <small>{row.requested - row.received} still requested</small>}</>,
            <div className="actions">{actionsFor(row, location, distribution).map(value =>
              <button onClick={() => setSelection({ id: row.id, action: value })} key={value}>{value === 'replenish' ? 'Escalate' : value[0].toUpperCase() + value.slice(1)}</button>)}</div>],
        }))} />
    </div>
    {selected && action && <div className="panel action-panel">
      <div className="panel-heading"><h2 className="capitalize">{action === 'replenish' ? 'Escalate shortage' : `${action} ${selected.item}`}</h2><button onClick={() => setSelection(undefined)}>Close</button></div>
      <p>{selected.source} → {selected.destination}</p>
      {sourcing.data && <p>Usable here <strong>{sourcing.data.own} {selected.unit}</strong>
        {' · '}Largest eligible batch <strong>{sourcing.data.largest_batch}</strong></p>}
      <Feedback error={sourcing.error} />
      {action === 'approve' && <p className="muted">Approval reserves the approved quantity immediately. Escalate a shortage to a connected facility.</p>}

      <form key={selected.id + action} onSubmit={event => {
        const values = fields(event);
        if (followup) {
          void transition.submit('requests/submit/', {
            location, source: action === 'request balance' ? selected.source_id : values.source,
            related_request: selected.id, medicine: selected.medicine, quantity: Number(values.quantity), reason: values.remarks,
          });
          return;
        }
        void transition.submit('requests/' + selected.id + '/transition/', {
          action, reserve_now: action === 'approve', location, ...values, quantity: Number(values.quantity ?? 0), held: Number(values.held ?? 0),
        });
      }}>
        <div className="form-grid">
          {action === 'replenish' && <label>Send request to<select name="source" required>
            <option value="">Choose a connected facility</option>
            {(sourcing.data?.options ?? []).map(site => <option key={site.id} value={site.id}>
              {site.name} · {site.relationship}{site.quantity === null ? '' : ' · ' + site.quantity + ' usable'}
            </option>)}
          </select></label>}
          {(followup || ['approve', 'receive'].includes(action)) && <label>{action === 'receive' ? 'Accepted quantity' : followup ? 'Requested quantity' : 'Approved quantity'}
            <input name="quantity" type="number" min={action === 'receive' ? 0 : 1} max={action === 'receive' ? selected.approved - selected.received : followup ? shortfall : Math.min(selected.requested, sourcing.data?.largest_batch ?? 0)} required /></label>}
          {action === 'receive' && <label>Quarantine quantity<input name="held" type="number" min={0} defaultValue={0} required /></label>}
          {action === 'reserve' && <label>Eligible batch<select name="batch" required><option value="">Select batch</option>
            {(inventory.data?.rows ?? []).filter(row => row.code === code && row.usable && row.quantity >= selected.approved)
              .map(row => <option value={row.batch_id} key={row.id}>{row.batch} · {day(row.expires_on)} · {row.quantity} {row.unit}</option>)}
          </select></label>}
          {action === 'dispatch' && <label>Challan reference<input name="challan" required maxLength={120} /></label>}
          <label>Remarks<input name="remarks" maxLength={200} required={followup || ['return', 'reject', 'cancel'].includes(action)} /></label>
        </div>
        <Feedback error={transition.error} success={transition.result && 'Decision recorded. The table reflects the updated status.'} />
        <button className="primary" disabled={transition.busy || (action === 'approve' && !sourcing.data?.largest_batch) || (action === 'replenish' && !sourcing.data?.options.length) || !actionsFor(selected, location, distribution).includes(action)}>Confirm {action === 'replenish' ? 'Escalate' : action[0].toUpperCase() + action.slice(1)}</button>
      </form>
      <details><summary>Decision history</summary><ul>{selected.history.map((entry, index) =>
        <li key={index}>{dateTime(entry.time)} · {entry.action} {entry.remarks}</li>)}</ul></details>
    </div>}
  </>;
}

export type Alert = {id: string; item: string; batch: string; location: string; recipient: string; days: number; expires_on: string; acknowledged: boolean};

export function Alerts({ rows, changed }: { rows: Alert[]; changed: () => void }) {
  const form = useSubmit(changed);
  return <>
    <Feedback error={form.error} />
    <Table columns={['Item / batch', 'Holding location', 'Expiry', 'Alert recipient', 'Acknowledgement']} rows={rows.map(row => ({
      id: row.id, cells: [<>{row.item}<small>{row.batch}</small></>, row.location,
        <>{day(row.expires_on)}<small>{row.days <= 0 ? 'Expired' : row.days + ' days remaining'}</small></>, row.recipient,
        row.acknowledged ? <Status value="acknowledged" /> :
          <button disabled={form.busy} onClick={() => void form.submit('alerts/' + row.id + '/acknowledge/', {})}>Acknowledge</button>],
    }))} empty="No open expiry alerts for your assignment." />
  </>;
}

export function Report({ route, columns, keys, refresh }: {
  route: string; columns: string[]; keys: string[]; refresh: number;
}) {
  const { data, error } = useRead<{ rows: Record<string, string | number>[]; limited?: boolean }>(route, refresh);
  return <>
    {route === 'reports/' && data && <div className="actions">
      <a className="download" href="/api/v1/reports/stock.csv" download>Download stock CSV</a>
      <button onClick={() => window.print()}>Print report</button>
      {data.limited && <span className="muted">Showing 250 rows. The CSV includes the full authorized report.</span>}
    </div>}
    <Feedback error={error} /><Table columns={columns} rows={(data?.rows ?? []).map((row, index) => ({
    id: index, cells: keys.map(key => key.includes('recorded_at') ? dateTime(String(row[key])) : String(row[key] ?? '')),
  }))} /></>;
}

export function Quality({ posting, refresh, changed, alerts }: Props & { alerts: Alert[] }) {
  const locationId = posting.location.id;
  const inventory = useRead<InventoryData>('inventory/', refresh);
  const form = useSubmit(changed);
  const batchRows = (inventory.data?.rows ?? []).filter(row => row.bucket === 'available');
  const local = batchRows.filter(row => row.location_id === locationId);
  const cds = posting.position_code === 'cds';
  const [mode, setMode] = useState<'segregate' | 'recall'>('segregate');
  const possible = mode === 'recall' ? [...new Map(batchRows.map(row => [row.batch_id, row])).values()] : local;
  return <>
    <section className="panel"><h2>Expiry inbox</h2><Alerts rows={alerts} changed={changed} /></section>
    {['cds', 'ds', 'pharmacist'].includes(posting.position_code) && <section className="panel">
      <h2>Batch quality action</h2>
      <form onSubmit={event => {
        const values = fields(event);
        void form.submit('quality/' + mode + '/', { ...values, location: locationId, quantity: Number(values.quantity ?? 0) });
      }}>
        <div className="form-grid">
          {cds && <label>Action<select value={mode} onChange={event => setMode(event.target.value as 'segregate' | 'recall')}>
            <option value="segregate">Segregate at this location</option><option value="recall">Recall batch across all locations</option>
          </select></label>}
          <label>Batch<select name="batch" required key={mode}><option value="">Choose a batch</option>
            {possible.map(row => <option key={row.batch_id} value={row.batch_id}>{row.item} · {row.batch} · {day(row.expires_on)}</option>)}
          </select></label>
          {mode === 'segregate' && <>
            <label>Destination bucket<select name="disposition"><option value="quarantine">Quarantine</option>
              <option value="damaged">Damaged</option><option value="expired">Expired</option></select></label>
            <label>Quantity<input type="number" name="quantity" required min={1} max={10000000} /></label>
          </>}
          <label>Reason<input name="reason" required maxLength={120} /></label>
        </div>
        <Feedback error={form.error ?? inventory.error} success={form.result && 'Batch action posted to the stock ledger.'} />
        <button className="primary" disabled={form.busy || !possible.length}>{mode === 'recall' ? 'Confirm recall' : 'Post segregation'}</button>
      </form>
    </section>}
  </>;
}

export function Administration({ posting, refresh, changed }: Props) {
  const { data, error } = useRead<{
    locations: {id: string; name: string; code: string; kind: string}[];
    people: {id: number; employee__employee_code: string; employee__is_active: boolean; position: string; location__name: string}[];
  }>('administration/', refresh);
  const location = posting.location.id;
  const create = useSubmit(changed);
  const disable = useSubmit(changed);
  const [selected, setSelected] = useState('');
  const parent = data?.locations.find(row => row.id === selected);
  const kinds: Record<string, string[]> = {CDS: ['DS'], DS: ['UPHC', 'RPHC'], UPHC: ['HWC'], RPHC: ['HWC']};
  return <>
    <Feedback error={error} />
    <section className="panel">
      <h2>Facility directory</h2>
      <Table columns={['Facility code', 'Name', 'Type']} rows={(data?.locations ?? []).map(row => ({
        id: row.id, cells: [row.code, row.name, row.kind],
      }))} />
      <form onSubmit={event => {
        const values = fields(event);
        void create.submit('administration/locations/', { ...values, location });
      }}>
        <div className="form-grid">
          <label>Parent location<select name="parent" value={selected} onChange={event => setSelected(event.target.value)} required>
            <option value="">Choose a parent</option>{(data?.locations ?? []).filter(row => row.kind in kinds)
              .map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
          </select></label>
          <label>Facility type<select name="kind" required key={selected}><option value="">Choose a type</option>
            {(kinds[parent?.kind ?? ''] ?? []).map(kind => <option value={kind} key={kind}>{kind}</option>)}
          </select></label>
          <label>Unique facility code<input maxLength={40} name="code" required /></label>
          <label>Facility name<input maxLength={200} name="name" required /></label>
        </div>
        <Feedback error={create.error} success={create.result && 'Facility added to the directory.'} />
        <button className="primary" disabled={create.busy}>Add facility</button>
      </form>
    </section>
    <section className="panel">
      <h2>Demo employee assignments</h2>
      <Feedback error={disable.error} success={disable.result && 'Account disabled.'} />
      <Table columns={['Employee', 'Assignment', 'Location', 'Status', 'Action']} rows={(data?.people ?? []).map(row => ({
        id: row.id, cells: [row.employee__employee_code, row.position, row.location__name,
          <Status value={row.employee__is_active ? 'active' : 'disabled'} />,
          row.employee__is_active && row.position !== 'admin' ? <button disabled={disable.busy} onClick={() => {
            if (window.confirm('Disable ' + row.employee__employee_code + ' and revoke its access?')) {
              void disable.submit('administration/deactivate/', { location, employee_code: row.employee__employee_code });
            }
          }}>Disable</button> : null],
      }))} />
    </section>
  </>;
}

export function Catalog({ posting, refresh, changed }: Props) {
  const { data, error } = useRead<InventoryData>('inventory/', refresh);
  const form = useSubmit(changed);
  return <section className="panel">
    <h2>Medicine catalog</h2>
    <Feedback error={error} />
    <Table columns={['Code', 'Medicine', 'Strength', 'Base unit', 'Barcode']} rows={(data?.medicines ?? []).map(item => ({
      id: item.id, cells: [item.code, item.name, item.strength, item.unit, item.barcode ?? '—'],
    }))} />
    <form onSubmit={event => {
      const values = fields(event);
      void form.submit('catalog/medicines/', { ...values, location: posting.location.id });
    }}>
      <div className="form-grid">
        <label>Item code<input name="code" maxLength={40} required /></label>
        <label>Medicine name<input name="name" maxLength={120} required /></label>
        <label>Strength<input name="strength" maxLength={60} /></label>
        <label>Form<input name="form" maxLength={60} placeholder="Tablet, sachet, pad" required /></label>
        <label>Base unit<input name="unit" maxLength={40} required /></label>
        <label>Unique barcode<input name="barcode" maxLength={80} /></label>
      </div>
      <Feedback error={form.error} success={form.result && 'Medicine created.'} />
      <button className="primary" disabled={form.busy}>Add medicine</button>
    </form>
  </section>;
}

export function Counts({ posting, refresh, changed }: Props) {
  type Count = {id: string; location: string; item: string; batch: string; expected: number; physical: number;
    status: string; reason: string; decision_reason: string | null; can_review: boolean};
  const location = posting.location.id;
  const local = useRead<InventoryData>('inventory/?location=' + location, refresh);
  const counts = useRead<{rows: Count[]}>('counts/', refresh);
  const form = useSubmit(changed);
  const decision = useSubmit(changed);
  return <>
    {posting.position_code !== 'chief' && <section className="panel">
      <h2>Record physical count</h2>
      <p className="muted">Your direct parent reviews the variance before stock changes. The Chief Pharmacy Officer reviews counts at CDS.</p>
      <form onSubmit={event => {
        const values = fields(event);
        void form.submit('counts/submit/', { ...values, location, physical: Number(values.physical) });
      }}>
        <div className="form-grid">
          <label>Batch<select name="batch" required><option value="">Choose a batch</option>
            {(local.data?.rows ?? []).filter(row => row.bucket === 'available').map(row =>
              <option key={row.id} value={row.batch_id}>{row.item} · {row.batch} · {row.quantity} {row.unit}</option>)}
          </select></label>
          <label>Physical quantity<input name="physical" required type="number" min={0} max={10000000} /></label>
          <label>Reason or count reference<input name="reason" required maxLength={120} /></label>
        </div>
        <Feedback error={form.error ?? local.error} success={form.result && 'Count submitted for independent review.'} />
        <button className="primary" disabled={form.busy}>Submit count</button>
      </form>
    </section>}
    <section className="panel">
      <h2>Stock count register</h2>
      <Feedback error={decision.error ?? counts.error} success={decision.result && 'Count decision recorded.'} />
      <Table columns={['Facility', 'Medicine / batch', 'Recorded / physical', 'Status', 'Review']}
        rows={(counts.data?.rows ?? []).map(row => ({
          id: row.id, cells: [row.location, <>{row.item}<small>{row.batch}</small></>, row.expected + ' / ' + row.physical,
            <><Status value={row.status} /><small>{row.reason}</small></>,
            row.can_review ? <form className="inline-form" onSubmit={event => {
              const values = fields(event);
              void decision.submit('counts/' + row.id + '/decide/', { ...values, location });
            }}>
              <select aria-label="Count decision" name="action"><option value="approve">Approve</option><option value="reject">Reject</option></select>
              <input aria-label="Count remarks" name="remarks" required placeholder="Remarks" maxLength={120} />
              <button disabled={decision.busy}>Record decision</button>
            </form> : row.decision_reason],
        }))} />
    </section>
  </>;
}
