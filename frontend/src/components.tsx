import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react';
import { api, ApiError, describe, readable } from './api';

export function useRead<T>(path: string | null, refresh = 0): { data?: T; error?: string } {
  const [result, setResult] = useState<{ path: string; data?: T; error?: string }>();
  useEffect(() => {
    if (path === null) return;
    const controller = new AbortController();
    api<T>(path, undefined, controller.signal).then(
      data => setResult({ path, data }),
      error => { if (!controller.signal.aborted) setResult({ path, error: describe(error) }); },
    );
    return () => controller.abort();
  }, [path, refresh]);
  return result?.path === path ? result : {};
}

export function Feedback({ error, success }: {error?: string; success?: string}) {
  if (error) return <p className="feedback error" role="alert">{error}</p>;
  if (success) return <p className="feedback success" role="status">{success}</p>;
  return null;
}

export function Status({ value }: { value: string }) {
  return <span className={'status status-' + value}>{readable(value)}</span>;
}

export function Table({ columns, rows, empty = 'No records to show.' }: {
  columns: string[]; rows: { id: string | number; cells: ReactNode[] }[]; empty?: string;
}) {
  if (!rows.length) return <div className="empty">{empty}</div>;
  return <div className="table-wrap"><table><thead><tr>{columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead>
    <tbody>{rows.map(row => <tr key={row.id}>{row.cells.map((cell, index) => <td key={index}>{cell}</td>)}</tr>)}</tbody></table></div>;
}

export function useSubmit(onPosted: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [result, setResult] = useState<{ id?: string; amount_inr?: string }>();
  const pending = useRef<{ signature: string; key: string } | undefined>(undefined);
  const running = useRef(false);
  async function submit(path: string, data: object) {
    if (running.current) return false;
    const signature = JSON.stringify([path, data]);
    if (pending.current && pending.current.signature !== signature) {
      setError('A previous submission has an unknown status. Restore its fields and retry, or refresh to verify the result.');
      return false;
    }
    const key = pending.current?.key ?? crypto.randomUUID();
    pending.current = { signature, key };
    running.current = true;
    setBusy(true);
    setError(undefined);
    setResult(undefined);
    try {
      setResult(await api(path, { ...data, key }));
      pending.current = undefined;
      onPosted();
      return true;
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) pending.current = undefined;
      setError(describe(failure));
      return false;
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  return { submit, busy, error, result };
}

export const fields = (event: FormEvent<HTMLFormElement>) => {
  event.preventDefault();
  return Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
};

export type Medicine = {id: string; name: string; code: string; strength: string; unit: string; barcode: string | null};

export function Medicines({ items, name = 'medicine' }: {items: Medicine[]; name?: string}) {
  const [value, setValue] = useState('');
  const [scan, setScan] = useState('');
  const [error, setError] = useState('');
  const [matchedByScan, setMatchedByScan] = useState(false);
  function match(code: string) {
    const item = items.find(option => option.barcode === code.trim() || option.code === code.trim());
    if (item) {
      setValue(item.id);
      setMatchedByScan(true);
      setError('');
    } else {
      setError('Code not found. Select the medicine manually.');
    }
  }
  return <>
    <label>Medicine<select aria-label="Medicine" required name={name} value={value} onChange={event => {
      setValue(event.target.value); setMatchedByScan(false); setError('');
    }}><option value="">Select a medicine</option>
      {items.map(item => <option value={item.id} key={item.id}>{item.code} · {item.name} {item.strength} ({item.unit})</option>)}
    </select></label>
    <label>Barcode or item code <span className="muted">(optional)</span>
      <input value={scan} onChange={event => setScan(event.target.value)}
        placeholder="Scan or type, then press Enter" onKeyDown={event => {
          if (event.key === 'Enter') { event.preventDefault(); match(scan); }
        }} />
      {error && <span role="alert" className="field-error">{error}</span>}
    </label>
    <input type="hidden" name={name + '_entry'} value={matchedByScan ? 'scan' : 'manual'} />
  </>;
}
