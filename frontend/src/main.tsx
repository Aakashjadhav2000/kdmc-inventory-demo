import { CommandReport } from "./command-report";
import demoAccounts from './demo-accounts.json';
import { type FormEvent, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { api, describe, type Location, type Posting, type Session } from './api';
import { Feedback, fields, useRead } from './components';
import { Procurement, VendorWorkspace } from './procurement';
import { Administration, type Alert, Catalog, Counts, Distribution, Inventory, Pharmacy, Quality, Receiving, Report } from './workspaces';
import './style.css';

const nav: Record<string, { name: string; subtitle: string; symbol: string }> = {
  dashboard: { name: 'Overview', subtitle: 'Your assigned workspace and clear next actions.', symbol: '▦' },
  pharmacy: { name: 'Pharmacy', subtitle: 'Register demo patients, verify stock, and record free dispensing.', symbol: '✚' },
  inventory: { name: 'Inventory', subtitle: 'Track batch quantities and expiry across your authorized locations.', symbol: '▤' },
  catalog: { name: 'Medicine catalog', subtitle: 'Maintain item codes, base units and barcodes.', symbol: '⊞' },
  receiving: { name: 'CDS receiving', subtitle: 'Verify external receipts and post accepted or held inventory.', symbol: '↓' },
  demand: { name: 'Stock requests', subtitle: 'Submit and review demand between directly linked facilities.', symbol: '≡' },
  distribution: { name: 'Distribution', subtitle: 'Reserve, dispatch, and verify incoming and outgoing stock.', symbol: '⇄' },
  quality: { name: 'Quality & expiry', subtitle: 'Review expiry alerts for your locations and their direct children.', symbol: '◷' },
  counts: { name: 'Stock counts', subtitle: 'Record physical counts and review inventory variances.', symbol: '≔' },
  procurement: { name: 'Procurement', subtitle: 'Review tenders, bids, approvals, and purchase orders.', symbol: '◇' },
  vendor: { name: 'Vendor portal', subtitle: 'Quote on notices and record deliveries against your orders.', symbol: '▱' },
  reports: { name: 'Reports', subtitle: 'Review stock by location, medicine, stock bucket, and unit.', symbol: '▧' },
  command_report: { name: 'Insights dashboard', subtitle: 'Explore regional stock, dispensing and expiry across authorized facilities.', symbol: '▧' },
  administration: { name: 'Administration', subtitle: 'Review the facility directory and reporting hierarchy.', symbol: '⚙' },
  audit: { name: 'Audit', subtitle: 'Review posting history by location, actor, and action.', symbol: '◎' },
  ledger: { name: 'Stock ledger', subtitle: 'Trace individual quantity movements by batch and location.', symbol: '▥' },
};

function Mark() {
  return <span className="mark" aria-hidden="true">✚</span>;
}

function Login({ initial, signedIn }: {initial: Session | undefined; signedIn: (value: Session) => void}) {
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState('');
  const [revealed, setRevealed] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    const values = fields(event);
    setBusy(true);
    setError(undefined);
    try {
      const next = await api<Session>('session/sign-in/', values);
      signedIn(next);
    } catch (failure) {
      setError(describe(failure));
    } finally {
      setBusy(false);
    }
  }
  return <div className="login-layout">
    <aside className="login-context">
      <div className="brand"><Mark /><div>KDMC Healthcare<small>Medical Health Department</small></div></div>
      <div className="login-story">
        <h1>Medical inventory<br />and distribution</h1>
        <p>Central Drug Store, regional stores, and health facilities share a record of stock, demand, and dispensing.</p>
        <div className="login-diagram" aria-label="Distribution hierarchy">
          <span className="diagram-node">Central Drug Store</span><span className="diagram-line" aria-hidden="true"></span>
          <div className="diagram-branches"><span>Kalyan DS</span><span>Dombivali DS</span></div>
          <span className="diagram-line" aria-hidden="true"></span>
          <span className="diagram-node">Health centres and HWCs</span>
        </div>
      </div>
      <p className="context-footer">Kalyan-Dombivli Municipal Corporation</p>
    </aside>
    <main className="login-main">
      <div className="login-card">
        {initial?.demo && <span className="mode">Demo environment</span>}
        <h2>Sign in to KDMC</h2>
        <p className="muted">Use the employee ID assigned to your position.</p>
        <form onSubmit={submit}>
          <label>Employee ID<input autoComplete="username" name="employee_code" placeholder="e.g. DEMO-KUPHC"
            maxLength={64} required value={code} onChange={event => setCode(event.target.value.toUpperCase())} /></label>
          <div className="password-field"><label htmlFor="employee-password">Password</label><div className="password-wrap"><input id="employee-password" autoComplete="current-password" name="password"
            type={revealed ? 'text' : 'password'} placeholder="Enter your password" maxLength={128} required />
            <button type="button" onClick={() => setRevealed(!revealed)}>{revealed ? 'Hide' : 'Show'}</button></div></div>
          <Feedback error={error ?? (!initial ? 'Could not connect to the KDMC application server.' : undefined)} />
          <button className="primary sign-in" disabled={busy || !initial?.demo}>{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
        {initial?.demo && <details className="demo-accounts">
          <summary>Choose a demo employee ID</summary>
          <label className="demo-account-picker">Demo facility or position
            <select value={demoAccounts.some(account => account.id === code) ? code : ''}
              onChange={event => setCode(event.target.value)}>
              <option value="">Select a demo account</option>
              {demoAccounts.map(account => <option key={account.id} value={account.id}>
                {account.id} · {account.label}
              </option>)}
            </select>
          </label>
        </details>}
      </div>
    </main>
  </div>;
}

function Directory({ rows }: {rows: Location[]}) {
  const branches = new Map<string | null, Location[]>();
  for (const row of rows) {
    const siblings = branches.get(row.parent_id) ?? [];
    siblings.push(row);
    branches.set(row.parent_id, siblings);
  }

  function renderBranch(parentId: string | null) {
    return <ul className="directory">
      {(branches.get(parentId) ?? []).map(row => {
        const label = <><span>{row.name}</span><small>{row.code}</small></>;
        return <li key={row.id}>
          {branches.has(row.id)
            ? <details open={parentId === null}>
                <summary><span className="directory-label">{label}</span></summary>
                {renderBranch(row.id)}
              </details>
            : <span className="directory-label directory-leaf">{label}</span>}
        </li>;
      })}
    </ul>;
  }

  return renderBranch(null);
}

function Dashboard({ posting, locations, alerts, open }: {
  posting: Posting; locations: Location[]; alerts: Alert[]; open: (route: string) => void;
}) {
  const unread = alerts.filter(alert => !alert.acknowledged).length;
  const vendor = posting.position_code === 'vendor';
  return <>
    <div className="hero">
      <div><p className="eyebrow">{posting.position}</p><h2>{vendor ? 'Supplier workspace' : posting.location.name}</h2>
        <p>{vendor ? 'Review notices, submit bids, and record deliveries.' : 'Review your assigned locations and continue to a workspace.'}</p></div>
      <div className="hero-actions">
        {posting.workspaces.includes('pharmacy') && <button className="primary light" onClick={() => open('pharmacy')}>New dispense</button>}
        {posting.workspaces.includes('inventory') && <button className="primary light" onClick={() => open('inventory')}>View inventory</button>}
        {vendor && <button className="primary light" onClick={() => open('vendor')}>Open vendor portal</button>}
      </div>
    </div>
    <div className="overview-grid">
      {!vendor && <section className="panel">
        <div className="panel-heading"><h2>Location directory</h2><span className="count">{locations.length}</span></div>
        {locations.length ? <Directory rows={locations} /> : <p className="muted">No directory locations assigned.</p>}
      </section>}
      <section className="panel">
        <div className="panel-heading"><h2>Workspaces</h2>{unread > 0 && <span className="mode">{unread} unread alerts</span>}</div>
        <div className="workspace-list">{posting.workspaces.map(route => <button key={route} onClick={() => open(route)}>
          <span aria-hidden="true">{nav[route].symbol}</span><span><strong>{nav[route].name}</strong><small>{nav[route].subtitle}</small></span><span aria-hidden="true">→</span>
        </button>)}</div>
      </section>
    </div>
  </>;
}

function Workspace({ session, signedOut }: {session: Session; signedOut: (result: Session) => void}) {
  const employee = session.employee!;
  const [postingId, setPostingId] = useState(employee.postings[0]?.id);
  const [route, setRoute] = useState('dashboard');
  const [version, setVersion] = useState(0);
  const [timer, setTimer] = useState(0);
  const [signoutError, setSignoutError] = useState<string>();
  const [menu, setMenu] = useState(false);
  const posting = employee.postings.find(item => item.id === postingId);
  const vendor = posting?.position_code === 'vendor';
  const directory = useRead<{locations: Location[]}>(vendor ? null : 'locations/', version);
  const alerts = useRead<{ rows: Alert[] }>(posting?.workspaces.includes('quality') ? 'alerts/' : null, version + timer);
  const [dismissed, setDismissed] = useState<string>();
  const unread = alerts.data?.rows.filter(row => !row.acknowledged) ?? [];
  const nextAlert = unread[0];
  const alertSignature = unread.map(row => row.id).join(',');
  const refresh = () => setVersion(count => count + 1);
  const open = (target: string) => { setRoute(target); setMenu(false); };
  useEffect(() => {
    const interval = window.setInterval(() => setTimer(tick => tick + 1), 30000);
    return () => window.clearInterval(interval);
  }, []);
  async function signOut() {
    try { signedOut(await api<Session>('session/sign-out/', {})); }
    catch (failure) { setSignoutError(describe(failure)); }
  }
  if (!posting) return <main className="panel"><h1>No active assignment</h1><button onClick={() => void signOut()}>Sign out</button><Feedback error={signoutError} /></main>;
  const routes = ['dashboard', ...posting.workspaces];
  if (routes.includes('inventory')) routes.splice(routes.indexOf('inventory') + 1, 0, 'ledger');
  const current = routes.includes(route) ? route : 'dashboard';
  const props = { posting, refresh: version, changed: refresh };
  let page;
  switch (current) {
    case 'pharmacy': page = <Pharmacy {...props} />; break;
    case 'inventory': page = <Inventory refresh={version} locations={directory.data?.locations ?? []} />; break;
    case 'catalog': page = <Catalog {...props} />; break;
    case 'receiving': page = <Receiving {...props} />; break;
    case 'distribution':
    case 'demand': page = <Distribution {...props} distribution={current === 'distribution'} />; break;
    case 'procurement': page = <Procurement {...props} />; break;
    case 'vendor': page = <VendorWorkspace {...props} />; break;
    case 'quality': page = <Quality {...props} alerts={alerts.data?.rows ?? []} />; break;
    case 'counts': page = <Counts {...props} />; break;
    case 'ledger': page = <Report refresh={version} route="ledger/"
      columns={['Time', 'Action', 'Site', 'Medicine', 'Batch', 'Bucket', 'Change', 'Balance']}
      keys={['event__recorded_at', 'event__kind', 'balance__location__name', 'balance__batch__medicine__name',
        'balance__batch__lot', 'balance__bucket', 'delta', 'resulting_quantity']} />; break;
    case 'command_report': page = <CommandReport refresh={version} />; break;
    case 'reports': page = <Report refresh={version} route="reports/"
      columns={['Location', 'Medicine', 'Code', 'Bucket', 'Quantity', 'Unit']}
      keys={['location__name', 'batch__medicine__name', 'batch__medicine__code', 'bucket', 'quantity', 'batch__medicine__unit']} />; break;
    case 'audit': page = <Report refresh={version} route="audit/"
      columns={['Time', 'Location', 'Actor', 'Action', 'Entry method']}
      keys={['recorded_at', 'location__name', 'actor__employee_code', 'kind', 'entry_method']} />; break;
    case 'administration': page = <Administration {...props} />; break;
    default: page = <Dashboard posting={posting} locations={directory.data?.locations ?? []} alerts={alerts.data?.rows ?? []} open={open} />;
  }
  return <div className="app-shell">
    <a className="skip-link" href="#main">Skip to content</a>
    <aside className={'sidebar' + (menu ? ' open' : '')}>
      <div className="brand"><Mark /><div>KDMC Healthcare<small>Medical inventory</small></div></div>
      <nav aria-label="Workspaces">
        {routes.map(target => <button key={target} aria-current={current === target ? 'page' : undefined} onClick={() => open(target)}>
          <span aria-hidden="true">{nav[target].symbol}</span>{nav[target].name}
          {target === 'quality' && unread.length > 0 && <span className="badge">{unread.length}</span>}
        </button>)}
      </nav>
      <div className="sidebar-footer"><span className="dot"></span> Synthetic data only</div>
    </aside>
    <div className="app-body">
      <header className="topbar">
        <button className="menu-toggle" aria-expanded={menu} onClick={() => setMenu(!menu)}>Menu</button>
        {employee.postings.length > 1 ? <label className="assignment">Assignment
          <select value={postingId} onChange={event => { setPostingId(Number(event.target.value)); setRoute('dashboard'); }}>
            {employee.postings.map(value => <option value={value.id} key={value.id}>{value.position} · {value.location.name}</option>)}
          </select></label> : <div className="top-location"><strong>{vendor ? 'Vendor portal' : posting.location.name}</strong><small>{posting.position}</small></div>}
        <div className="top-actions">
          <span className="mode">Demo</span><span className="employee-code">{employee.employee_code}</span>
          <button onClick={() => void signOut()}>Sign out</button>
        </div>
      </header>
      <main id="main" className="content">
        <div className="page-heading"><div><h1>{nav[current].name}</h1><p>{nav[current].subtitle}</p></div>
          <button onClick={refresh}>Refresh</button></div>
        <Feedback error={signoutError || directory.error || (current === 'quality' ? alerts.error : undefined)} />
        {nextAlert && dismissed !== alertSignature && current !== 'quality' && <div className="alert-banner" role="status">
          <span><strong>Expiry alert</strong> · {nextAlert.item}, batch {nextAlert.batch}, at {nextAlert.location}.</span>
          <div className="actions"><button onClick={() => open('quality')}>View alerts</button>
            <button onClick={() => setDismissed(alertSignature)}>Dismiss banner</button></div>
        </div>}
        <div className="page-content" key={posting.id + current}>{page}</div>
      </main>
    </div>
  </div>;
}

function App() {
  const [state, setState] = useState<Session | undefined>();
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    api<Session>('session/').then(setState, () => setState(undefined)).finally(() => setLoading(false));
  }, []);
  if (loading) return <main className="startup" role="status">Opening KDMC Healthcare…</main>;
  return state?.employee ? <Workspace session={state} signedOut={setState} /> : <Login initial={state} signedIn={setState} />;
}

const root = document.getElementById('root');
if (root) createRoot(root).render(<App />);

if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  void navigator.serviceWorker.register('/service-worker.js').catch(() => undefined);
}
