declare const __PULSE_DEMO__: boolean;
// Hosted builds are read-only; the local app still uses its full API.
export const DEMO_MODE = typeof __PULSE_DEMO__ !== 'undefined' && __PULSE_DEMO__;
export const DEMO_AS_OF = '2026-09-08T07:18:32+00:00';
export const SNAPSHOT_REQUESTED = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('mode') === 'snapshot';
type Bundle = Record<string, unknown> & {'v1/radar': {as_of:string}; health: {status:string}};
let archived: Promise<Bundle> | undefined;
let current: Promise<Bundle> | undefined;
let expires = 0;
const recent = new Map<string, Bundle>();
function remember(data:Bundle) {
  recent.set(data['v1/radar'].as_of, data);
  if(recent.size>8) recent.delete(recent.keys().next().value!);
  return data;
}
function snapshot() {
  archived ??= fetch('/snapshot.json').then(async response => {
    if(!response.ok) throw new Error('The example snapshot could not be loaded.');
    const data = await response.json() as Bundle;
    data.health.status = SNAPSHOT_REQUESTED?'snapshot':'fallback';
    return remember(data);
  }).catch(error=>{archived=undefined;throw error;});
  return archived;
}
async function live(at?:string) {
  const response=await fetch('/api/live'+(at?'?as_of='+encodeURIComponent(at):''), {signal:AbortSignal.timeout(10000)});
  if(!response.ok) throw new Error(at?'This live snapshot has expired. Return to Radar for current data.':'Live data is temporarily unavailable.');
  return remember(await response.json() as Bundle);
}
export async function pulseFetch(path:string):Promise<Response> {
  if(!DEMO_MODE) return fetch('/api/pulse/'+path);
  try {
    const query=new URL(path,'https://pulse.invalid/');
    const at=query.searchParams.get('as_of');
    let data:Bundle;
    if(at) {
      if(Date.parse(at)===Date.parse(DEMO_AS_OF)) data=await snapshot();
      else data=recent.get(at) ?? await live(at);
    } else if(SNAPSHOT_REQUESTED) data=await snapshot();
    else {
      if(!current || Date.now()>=expires) {
        expires=Date.now()+30000;
        current=live().catch(()=>snapshot());
      }
      data=await current;
    }
    const value=data[path.split('?')[0]];
    return Response.json(value??{detail:'This story has no observations in the selected snapshot.'},{status:value?200:404});
  } catch(error) {
    return Response.json({detail:error instanceof Error?error.message:'Data is unavailable.'},{status:503});
  }
}
