import { useState } from 'react';
import { day } from './api';
import { Feedback, fields, Table, useRead } from './components';

type Point = {
  facility: string; facility_id: string; region: string; region_id: string;
  dispensed: number; expired: number;
};
type ReportRow = Point & {
  code: string; medicine: string; unit: string; previous: number; on_hand: number;
  available: number; expiring: number; flags: string[];
};
type Option = { id: string; name: string };
type Result = {
  rows: ReportRow[]; total: number; chart_rows: ChartPoint[]; chart_unit: string;
  as_of: string; start: string; end: string; facilities: (Option & { region: string })[]; regions: Option[];
};
const flags = ['Expired stock', 'Expires within 30 days', 'No dispensing recorded', 'Higher dispensing', 'No usable stock'];
const colors = ['#12695d', '#3878a3', '#a36a20', '#6660a4', '#a54668'];
const number = (value: number) => value.toLocaleString('en-IN');

type ChartPoint = Point & { stocked: number; used: number; expired_lines: number; expiring_lines: number };
const measures = [
  { key: 'stocked', label: 'Medicines in stock', unit: 'medicine–facility records' },
  { key: 'used', label: 'Medicines dispensed', unit: 'medicine–facility records' },
  { key: 'expired_lines', label: 'Medicines with expired stock', unit: 'medicine–facility records' },
  { key: 'expiring_lines', label: 'Medicines expiring within 30 days', unit: 'medicine–facility records' },
  { key: 'dispensed', label: 'Units dispensed', unit: '' },
  { key: 'expired', label: 'Expired units on hand', unit: '' },
] as const;

function Charts({ rows, unit, choose }: {
  rows: ChartPoint[]; unit: string; choose: (key: 'region' | 'facility', value: string) => void;
}) {
  const [selected, setSelected] = useState<(typeof measures)[number]['key']>('stocked');
  const choices = unit ? measures : measures.slice(0, 4);
  const measure = choices.find(choice => choice.key === selected) ?? measures[0];
  const metric = measure.key;
  const regional = new Map<string, { name: string; value: number }>();
  for (const row of rows) {
    const previous = regional.get(row.region_id)?.value ?? 0;
    regional.set(row.region_id, { name: row.region, value: previous + row[metric] });
  }
  const total = rows.reduce((sum, row) => sum + row[metric], 0);
  let position = 0;
  const slices = [...regional].filter(([, row]) => row.value > 0).map(([id, row], index) => {
    const start = position;
    position += 100 * row.value / total;
    return { id, ...row, start, end: position, color: colors[index % colors.length] };
  });
  const bars = [...rows].filter(row => row[metric] > 0).sort((a, b) => b[metric] - a[metric]);
  return <section className="panel command-charts">
    <div className="panel-heading">
      <h2>Stock and dispensing charts</h2>
      <label>Chart measure<select value={metric} onChange={event => setSelected(event.target.value as typeof selected)}>
        {choices.map(choice => <option key={choice.key} value={choice.key}>{choice.label}</option>)}
      </select></label>
    </div>
    {total === 0 ? <p className="muted">No quantities recorded for this measure.</p> : <div className="overview-grid">
      <div className="regional-pie">
        <h3>Share by region</h3>
        <div className="report-pie" aria-hidden="true" style={{
          background: 'conic-gradient(' + slices.map(slice => `${slice.color} ${slice.start}% ${slice.end}%`).join(',') + ')',
        }}><strong>{number(total)}<small>{measure.unit || unit}</small></strong></div>
        <div className="chart-legend" aria-label="Filter by regional share">
          {slices.map(slice => <button key={slice.id} onClick={() => choose('region', slice.id)}>
            <span className="chart-swatch" style={{ background: slice.color }} aria-hidden="true" />
            {slice.name} · {number(slice.value)} ({(100 * slice.value / total).toFixed(1)}%)
          </button>)}
        </div>
      </div>
      <div className="chart-bars" aria-label="Filter by facility ranking">
        <h3>Facilities ranked by quantity or count</h3>
        {bars.map(row => <button key={row.facility_id} onClick={() => choose('facility', row.facility_id)}>
          <span>{row.facility}</span><strong>{number(row[metric])}</strong>
          <span className="chart-track" aria-hidden="true"><span style={{ width: (100 * row[metric] / bars[0][metric]) + '%' }} /></span>
        </button>)}
      </div>
    </div>}
  </section>;
}

export function CommandReport({ refresh }: { refresh: number }) {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [page, setPage] = useState(1);
  const query = new URLSearchParams(filters);
  const { data, error } = useRead<Result>('reports/command/?' + query + '&page=' + page, refresh);
  const [options, setOptions] = useState<{ regions: Option[]; facilities: Result['facilities'] }>();
  if (data && !options) setOptions({ regions: data.regions, facilities: data.facilities });
  const apply = (next: Record<string, string>) => { setPage(1); setFilters(next); };
  const choose = (key: 'region' | 'facility', value: string) => {
    apply({ ...filters, ...(key === 'region' ? { facility: '' } : {}), [key]: value });
  };
  return <>
    <Feedback error={error} />
    {data && <>
      <div className="insight-metrics">
        {[
          ['Facilities with stock', data.chart_rows.filter(row => row.stocked > 0).length],
          ['Medicines in stock by facility', data.chart_rows.reduce((sum, row) => sum + row.stocked, 0)],
          ['Medicines with expired stock by facility', data.chart_rows.reduce((sum, row) => sum + row.expired_lines, 0)],
          ['Facilities recording dispensing', data.chart_rows.filter(row => row.used > 0).length],
        ].map(([title, value]) => <div className="panel" key={title}>
          <small>{title}</small><strong>{number(Number(value))}</strong>
        </div>)}
      </div>
      <Charts rows={data.chart_rows} unit={data.chart_unit} choose={choose} />
      <p className="muted">Each medicine at each facility counts once. Filter to one medicine to chart actual units.</p>
    </>}
    <form className="panel" key={query.toString()} onSubmit={event => apply(fields(event))}>
      <div className="form-grid">
        <label>Medicine name or exact code<input name="medicine" type="search" maxLength={100} defaultValue={filters.medicine} /></label>
        <label>Region<select name="region" defaultValue={filters.region}>
          <option value="">All authorized regions</option>{options?.regions.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
        </select></label>
        <label>Facility<select name="facility" defaultValue={filters.facility}>
          <option value="">All authorized facilities</option>{options?.facilities.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
        </select></label>
        <label>Review flag<select name="flag" defaultValue={filters.flag}>
          <option value="">All records</option>{flags.map(flag => <option key={flag}>{flag}</option>)}
        </select></label>
        <label>Dispensing from<input type="date" name="start" defaultValue={filters.start} /></label>
        <label>Dispensing through<input type="date" name="end" defaultValue={filters.end} /></label>
        <label>Rank by<select name="sort" defaultValue={filters.sort}>
          <option value="dispensed">Most dispensed</option><option value="expired">Most expired on hand</option>
          <option value="expiring">Most expiring within 30 days</option><option value="available">Most usable stock</option>
        </select></label>
      </div>
      <div className="actions"><button className="primary">Apply filters</button>
        <button type="reset" onClick={() => apply({})}>Clear filters</button>
        {data && <a className="download" href={'/api/v1/reports/command.csv?' + query} download>Download filtered CSV</a>}
      </div>
    </form>
    {data && <p className="muted">Dispensing {day(data.start)} to {day(data.end)} · Stock as of {day(data.as_of)} · {number(data.total)} medicine–facility rows</p>}
    <Table columns={['Medicine', 'Region / facility', 'Dispensed', 'Prior period', 'On hand', 'Usable', 'Expired', 'Expires in 30 days', 'Review flags']}
      empty={error ? 'Report unavailable.' : data ? 'No records match these filters.' : 'Loading report…'}
      rows={(data?.rows ?? []).map(row => ({
        id: row.facility_id + row.code, cells: [
          <><button onClick={() => apply({ ...filters, medicine: row.code })}>{row.medicine}</button><small>{row.code} · {row.unit}</small></>,
          <>{row.region}<small>{row.facility}</small></>,
          number(row.dispensed), number(row.previous), number(row.on_hand), number(row.available),
          number(row.expired), number(row.expiring), row.flags.join(' · ') || '—',
        ],
      }))} />
    {data && <div className="actions">
      <button disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
      <span>Page {page}</span><button disabled={page * 50 >= data.total} onClick={() => setPage(page + 1)}>Next</button>
    </div>}
    <p className="muted">Higher dispensing flags a rise of at least 2× and 10 units compared with the preceding equal-length period. Review flags use recorded dispensing and stock movements. Use them to investigate possible data gaps or changes in demand.</p>
  </>;
}
