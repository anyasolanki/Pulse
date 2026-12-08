declare const __PULSE_DEMO__: boolean;
export const DEMO_MODE = typeof __PULSE_DEMO__ !== 'undefined' && __PULSE_DEMO__;
export const DEMO_AS_OF = '2026-09-08T07:18:32+00:00';
let snapshot: Promise<Record<string, unknown>> | undefined;
export async function pulseFetch(path: string): Promise<Response> {
  if (!DEMO_MODE) return fetch('/api/pulse/' + path);
  snapshot ??= fetch('/snapshot.json').then(async response => {
    if (!response.ok) throw new Error('The demo snapshot could not be loaded.');
    return response.json();
  }).catch(error => { snapshot = undefined; throw error; });
  const data = await snapshot;
  const endpoint = path.split('?')[0];
  const value = data[endpoint];
  return Response.json(value ?? {detail: 'This story is not included in the demo snapshot. Return to Radar to explore the available stories.'}, {status: value ? 200 : 404});
}
