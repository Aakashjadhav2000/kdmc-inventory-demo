import { useState } from 'react';
import { day, dateTime, type Posting } from './api';
import { Feedback, fields, Medicines, type Medicine, Status, Table, useRead, useSubmit } from './components';

type Bid = {id: string; vendor: string; price: string; evidence: string; eligible: boolean; qualification_reason: string};
type Delivery = {id: string; challan: string; quantity: number; status: string; accepted: number; held: number; lot: string; remarks: string};
type Order = {id: string; vendor: string; price: string; item: string; quantity: number; issued_at: string; deliveries: Delivery[]};
type Tender = {
  id: string; item: string; quantity: number; notice: string; status: string; closes_on: string;
  revision: number; step: number; position: string; assignee: string | null; recommendation: string | null;
  bids: Bid[]; decisions: {position: string; action: string; remarks: string; revision: number; time: string}[];
};
type VendorTender = Pick<Tender, 'id' | 'item' | 'quantity' | 'notice' | 'closes_on' | 'revision'> & {
  accepting_bids: boolean; bid: Bid | null;
};
type Props = {posting: Posting; refresh: number; changed: () => void};

function BidForm({ tender, posting, changed, vendors }: {
  tender: Tender | VendorTender; posting: Posting; changed: () => void; vendors?: {id: string; name: string}[];
}) {
  const form = useSubmit(changed);
  return <form onSubmit={event => {
    const values = fields(event);
    void form.submit('procurement/tenders/' + tender.id + '/bids/', {
      ...values, location: posting.location.id, revision: tender.revision,
    });
  }}>
    <div className="form-grid">
      {vendors && <label>Supplier<select name="vendor" required><option value="">Select supplier</option>
        {vendors.map(row => <option value={row.id} key={row.id}>{row.name}</option>)}
      </select></label>}
      <label>Unit price (INR)<input name="price" placeholder="0.00" inputMode="decimal" maxLength={13} required /></label>
      <label>Bid evidence reference<input name="evidence" maxLength={120} required /></label>
    </div>
    <Feedback error={form.error} success={form.result && 'Bid recorded.'} />
    <button disabled={form.busy} className="primary">{vendors ? 'Record external bid' : 'Submit quote'}</button>
  </form>;
}

function Orders({ rows, vendor, posting, changed }: {rows: Order[]; vendor?: boolean; posting: Posting; changed: () => void}) {
  const [selection, setSelection] = useState<string>();
  const form = useSubmit(changed);
  const location = posting.location.id;
  return <section className="panel">
    <h2>Purchase orders</h2>
    {!rows.length && <p className="muted">No purchase orders yet.</p>}
    {rows.map(order => {
      const received = order.deliveries.reduce((total, row) => total + row.accepted, 0);
      const pending = order.deliveries.filter(row => row.status === 'submitted').reduce((total, row) => total + row.quantity, 0);
      return <details key={order.id}>
        <summary>{order.item} · {order.vendor} · {received} / {order.quantity} accepted</summary>
        <p>Issued {day(order.issued_at)} · ₹{order.price} per unit · <span className="reference">{order.id}</span></p>
        <Table columns={['Challan / batch', 'Delivered', 'Accepted', 'Held', 'Status', 'Action']} rows={order.deliveries.map(row => ({
          id: row.id, cells: [<>{row.challan}<small>{row.lot}</small></>, row.quantity, row.accepted, row.held,
            <><Status value={row.status} /><small>{row.remarks}</small></>,
            !vendor && posting.position_code === 'cds' && row.status === 'submitted' ?
              <button onClick={() => setSelection(row.id)}>Verify delivery</button> : null],
        }))} />
        {selection && order.deliveries.some(row => row.id === selection && row.status === 'submitted') &&
          <form className="nested-form" key={selection} onSubmit={async event => {
            const values = fields(event);
            if (await form.submit('procurement/deliveries/' + selection + '/verify/', {
              location, accepted: Number(values.accepted), held: Number(values.held), remarks: values.remarks,
            })) setSelection(undefined);
          }}>
            <div className="form-grid">
              <label>Accepted quantity<input type="number" name="accepted" required min={0} /></label>
              <label>Held quantity<input type="number" name="held" required min={0} defaultValue={0} /></label>
              <label>Inspection remarks<input name="remarks" maxLength={200} /></label>
            </div>
            <Feedback error={form.error} />
            <button className="primary" disabled={form.busy}>Post inspection</button>
          </form>}
        {vendor && order.quantity > received + pending && <form className="nested-form" onSubmit={event => {
          const values = fields(event);
          void form.submit('vendor/orders/' + order.id + '/deliveries/', { ...values, location, quantity: Number(values.quantity) });
        }}>
          <div className="form-grid">
            <label>Challan<input name="challan" maxLength={120} required /></label>
            <label>Batch / lot<input name="lot" maxLength={80} required /></label>
            <label>Manufacturer<input name="manufacturer" maxLength={120} required /></label>
            <label>Manufacture date<input type="date" name="manufactured_on" required /></label>
            <label>Expiry date<input type="date" name="expires_on" required /></label>
            <label>Delivered quantity<input type="number" name="quantity" required min={1} max={order.quantity - received - pending} /></label>
          </div>
          <Feedback error={form.error} success={form.result && 'Delivery submitted for CDS verification.'} />
          <button className="primary" disabled={form.busy}>Submit delivery</button>
        </form>}
      </details>;
    })}
  </section>;
}

const bidCategories = {
  current: 'Current bids',
  review: 'Under review',
  past: 'Past revisions',
  completed: 'Completed bids',
};

type BidCategory = keyof typeof bidCategories;
type BidActivity = {
  id: string; tender_id: string; notice: string; item: string; vendor: string; revision: number;
  submitted_at: string; price: string; stage: string;
};

function BidRegister({ vendor, refresh, openTender, tenderIds }: {
  vendor: boolean; refresh: number; openTender?: (id: string) => void; tenderIds?: Set<string>;
}) {
  const [category, setCategory] = useState<BidCategory>('current');
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState('');
  const params = new URLSearchParams({ category, q: query, page: String(page) });
  const { data, error } = useRead<{ counts: Record<BidCategory, number>; rows: BidActivity[] }>(
    (vendor ? 'vendor/bids/?' : 'procurement/bids/?') + params, refresh,
  );
  return <section className="panel">
    <h2>{vendor ? 'My bid dashboard' : 'Bid oversight'}</h2>
    <div className="overview-grid" aria-label="Bid status">
      {Object.entries(bidCategories).map(([key, name]) => <button key={key} type="button"
        className={key === category ? 'primary' : undefined} aria-pressed={key === category}
        onClick={() => { setCategory(key as BidCategory); setPage(1); }}>
        {name}{data ? ' · ' + data.counts[key as BidCategory] : ''}
      </button>)}
    </div>
    <form onSubmit={event => { const values = fields(event); setQuery(values.q); setPage(1); }}>
      <label>Find a bid<input name="q" type="search" maxLength={100}
        placeholder={vendor ? 'Notice or medicine' : 'Notice, medicine or supplier'} /></label>
      <button type="submit">Search bids</button>
    </form>
    <Feedback error={error} />
    <Table columns={['Tender / medicine', ...(vendor ? [] : ['Supplier']), 'Submitted', 'Price per unit', 'Status']}
      empty={error ? 'Bid register unavailable.' : data ? 'No bids match this view.' : 'Loading bids…'}
      rows={(data?.rows ?? []).map(row => ({
        id: row.id,
        cells: [
          <>{openTender && tenderIds?.has(row.tender_id) ? <button type="button" onClick={() => openTender(row.tender_id)}>{row.notice}</button> : row.notice}
            <small>{row.item} · Revision {row.revision}</small></>,
          ...(vendor ? [] : [row.vendor]), dateTime(row.submitted_at), '₹' + row.price, row.stage,
        ],
      }))} />
    {data && (page > 1 || data.counts[category] > 25) && <div className="actions">
      <button disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
      <span>Page {page}</span>
      <button disabled={page * 25 >= data.counts[category]} onClick={() => setPage(page + 1)}>Next</button>
    </div>}
  </section>;
}

export function Procurement({ posting, refresh, changed }: Props) {
  const { data, error } = useRead<{
    tenders: Tender[]; medicines: Medicine[]; vendors: {id: string; name: string}[]; orders: Order[];
    demand: {id: string; destination__name: string; medicine__name: string; requested: number}[];
  }>('procurement/', refresh);
  const create = useSubmit(changed);
  const decision = useSubmit(changed);
  const cds = posting.position_code === 'cds';
  const location = posting.location.id;
  const [selected, setSelected] = useState<string>();
  const tender = data?.tenders.find(row => row.id === selected);
  function move(tender: Tender, action: string, extras = {}) {
    return decision.submit('procurement/tenders/' + tender.id + '/transition/', {
      location, action, step: tender.step, revision: tender.revision, ...extras,
    });
  }
  return <>
    <Feedback error={error} />
    <BidRegister vendor={false} refresh={refresh} openTender={setSelected}
      tenderIds={new Set(data?.tenders.map(row => row.id))} />
    {cds && <section className="panel">
      <h2>Record a tender notice</h2>
      <form onSubmit={event => {
        const values = fields(event);
        const { medicine_entry, ...payload } = values;
        void create.submit('procurement/tenders/', { ...payload, location, quantity: Number(values.quantity) });
      }}>
        <div className="form-grid">
          <Medicines items={data?.medicines ?? []} />
          <label>Quantity<input type="number" name="quantity" min={1} max={10000000} required /></label>
          <label>External notice reference<input name="notice" maxLength={120} required /></label>
          <label>Notice opens<input name="opened_on" type="date" required /></label>
          <label>Notice closes<input name="closes_on" type="date" required /></label>
          <label>Source stock request<select name="demand"><option value="">Direct CDS demand</option>
            {(data?.demand ?? []).map(row => <option key={row.id} value={row.id}>
              {row.medicine__name} × {row.requested} · {row.destination__name}
            </option>)}
          </select></label>
        </div>
        <Feedback error={create.error} success={create.result && 'Tender notice recorded.'} />
        <button className="primary" disabled={create.busy}>Record notice</button>
      </form>
    </section>}
    <section className="panel">
      <h2>{cds ? 'Tender register' : 'Approval register'}</h2>
      <Table columns={['Notice', 'Item', 'Closes', 'Status', 'Assigned step', '']} rows={(data?.tenders ?? []).map(row => ({
        id: row.id, cells: [row.notice, row.item + ' × ' + row.quantity, day(row.closes_on), <Status value={row.status} />,
          row.assignee ?? '—', <button onClick={() => setSelected(row.id)}>Review</button>],
      }))} />
    </section>
    {tender && <section className="panel">
      <div className="panel-heading"><h2>{tender.notice} · Revision {tender.revision}</h2><button onClick={() => setSelected(undefined)}>Close</button></div>
      {tender.recommendation && <p>Recommended supplier <strong>{tender.recommendation}</strong></p>}
      <Feedback error={decision.error} success={decision.result && 'Action recorded.'} />
      {cds && tender.status === 'open' && <BidForm tender={tender} posting={posting} changed={changed} vendors={data?.vendors ?? []} />}
      <Table columns={['Supplier', 'Unit price', 'Evidence', 'Qualification']} rows={tender.bids.map(bid => ({
        id: bid.id, cells: [bid.vendor, '₹' + bid.price, bid.evidence,
          cds && tender.status === 'open' ?
            <form className="inline-form" onSubmit={event => {
              const values = fields(event);
              void move(tender, 'qualify', { bid: bid.id, eligible: values.eligible === 'yes', remarks: values.remarks });
            }}>
              <select aria-label="Bid qualification" name="eligible" defaultValue={bid.eligible ? 'yes' : 'no'}>
                <option value="yes">Eligible</option><option value="no">Ineligible</option>
              </select>
              <input aria-label="Qualification reason" name="remarks" placeholder="Reason" defaultValue={bid.qualification_reason} required maxLength={200} />
              <button disabled={decision.busy}>Save</button>
            </form> : (bid.eligible ? 'Eligible · ' : 'Ineligible · ') + bid.qualification_reason],
      }))} />
      {cds && tender.status === 'open' && <button className="primary" disabled={decision.busy}
        onClick={() => void move(tender, 'recommend')}>Recommend lowest eligible bid</button>}
      {cds && tender.status === 'returned' && <form onSubmit={event => {
        const values = fields(event);
        void move(tender, 'restart', { ...values, quantity: Number(values.quantity) });
      }}>
        <div className="form-grid">
          <label>Revised notice<input name="notice" defaultValue={tender.notice} maxLength={120} required /></label>
          <label>New closing date<input type="date" name="closes_on" required /></label>
          <label>Revised quantity<input name="quantity" type="number" defaultValue={tender.quantity} min={1} required /></label>
        </div><button className="primary" disabled={decision.busy}>Open new revision</button>
      </form>}
      {tender.status === 'review' && tender.position === posting.position_code && <form onSubmit={event => {
        const values = fields(event);
        void move(tender, values.action, { remarks: values.remarks });
      }}>
        <div className="form-grid">
          <label>Decision<select name="action"><option value="approve">Approve</option><option value="return">Return for revision</option><option value="reject">Reject</option></select></label>
          <label>Remarks<input name="remarks" maxLength={200} /></label>
        </div><button className="primary" disabled={decision.busy}>Record decision</button>
      </form>}
      {cds && tender.status === 'approved' && <button className="primary" disabled={decision.busy}
        onClick={() => void move(tender, 'order')}>Issue purchase order</button>}
      {tender.decisions.length > 0 && <details open>
        <summary>Approval history</summary>
        <ul>{tender.decisions.map((entry, index) => <li key={index}>{dateTime(entry.time)} · Rev {entry.revision} · {entry.position} · {entry.action} {entry.remarks}</li>)}</ul>
      </details>}
    </section>}
    <Orders posting={posting} rows={data?.orders ?? []} changed={changed} />
  </>;
}

export function VendorWorkspace({ posting, refresh, changed }: Props) {
  const {data, error} = useRead<{vendor: string; orders: Order[]; tenders: VendorTender[]}>('vendor/', refresh);
  return <>
    <Feedback error={error} />
    <BidRegister vendor refresh={refresh} />
    <section className="panel">
      <h2>{data?.vendor ?? 'Supplier'} · Tender notices</h2>
      {!data?.tenders.length && <p className="muted">No notices to show.</p>}
      {data?.tenders.map(tender => <details key={tender.id}>
        <summary>{tender.notice} · {tender.item} × {tender.quantity}</summary>
        <p>Closes {day(tender.closes_on)} · Revision {tender.revision}</p>
        {tender.bid ? <p>Your quote ₹{tender.bid.price} per unit</p> :
          tender.accepting_bids ? <BidForm posting={posting} tender={tender} changed={changed} /> : <Status value="closed" />}
      </details>)}
    </section>
    <Orders vendor posting={posting} rows={data?.orders ?? []} changed={changed} />
  </>;
}
