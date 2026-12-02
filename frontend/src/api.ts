export type Location = { id: string; name: string; kind: string; code: string; parent_id: string | null };
export type Posting = {
  id: number;
  position: string;
  position_code: string;
  location: Pick<Location, 'id' | 'name' | 'kind'>;
  workspaces: string[];
};
export type Session = {
  employee: { employee_code: string; postings: Posting[] } | null;
  csrf_token: string;
  demo: boolean;
};

let csrfToken = '';

export class ApiError extends Error {
  constructor(public code: string, public status: number) {
    super(code);
  }
}

export async function api<T>(route: string, data?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch('/api/v1/' + route, {
    signal,
    cache: 'no-store',
    ...(data === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: JSON.stringify(data),
    }),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(result.error || 'request_failed', response.status);
  if (result.csrf_token) csrfToken = result.csrf_token;
  return result as T;
}

const errors: Record<string, string> = {
  invalid_credentials: 'Check your employee ID and password and try again.',
  try_again_later: 'Too many sign-in attempts. Try again in five minutes.',
  authentication_required: 'Your session has ended. Sign in again.',
  not_found: 'This record is unavailable for your current assignment.',
  invalid_transition: 'The status has changed. Refresh to see the available actions.',
  insufficient_stock: 'There is insufficient stock in this batch.',
  insufficient_eligible_stock: 'There is insufficient eligible stock to dispense these quantities.',
  batch_unusable: 'This batch cannot be released as available stock.',
  duplicate_demo_identity: 'A patient with this demo identity already exists at this facility.',
  idempotency_conflict: 'The previous submission may have succeeded. Refresh before starting a new submission.',
  remarks_required: 'Enter a reason for this decision or discrepancy.',
  demo_disabled: 'Demo sign-in is disabled on this server.',
};

export function describe(error: unknown) {
  if (!(error instanceof ApiError)) return 'The connection was interrupted. Retry the same submission or refresh to verify its status.';
  return errors[error.code] ?? error.code.replaceAll('_', ' ').replace(/^./, letter => letter.toUpperCase()) + '.';
}

export const day = (value: string) => new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric',
}).format(new Date(value));

export const dateTime = (value: string) => new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
}).format(new Date(value));

export const readable = (value: string) => value.replaceAll('_', ' ').replace(/^./, letter => letter.toUpperCase());
