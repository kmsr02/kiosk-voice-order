// Import from the kiosk's Node/Electron main process, not a customer screen.
export function handsetControl({ token, url = 'http://127.0.0.1:8790' }) {
  async function send(action) {
    const response = await fetch(`${url}/${action}`, {
      method: 'POST', headers: { Authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(15000),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Handset bridge unavailable');
    return result;
  }
  return { onHandsetLifted: () => send('start'), onHomeRequested: () => send('reset'), getState: () => send('state') };
}
