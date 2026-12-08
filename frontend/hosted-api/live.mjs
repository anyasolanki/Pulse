// Public, read-only endpoint. Redis credentials stay on the server.
export default async function handler(req, res) {
  res.setHeader('Content-Type', 'application/json');
  if (req.method !== 'GET') {
    res.setHeader('Allow', 'GET');
    return res.status(405).json({detail: 'Only GET is supported'});
  }
  const at = new URL(req.url, 'https://pulse.invalid').searchParams.get('as_of');
  if (at && (!/^\d{4}-\d{2}-\d{2}T[\d:.]+(?:Z|\+00:00)$/.test(at) || !Number.isFinite(Date.parse(at)))) {
    return res.status(400).json({detail: 'Invalid snapshot timestamp'});
  }
  try {
    const url = process.env.KV_REST_API_URL;
    const token = process.env.KV_REST_API_READ_ONLY_TOKEN;
    if (!url || !token) throw new Error('Storage unavailable');
    const response = await fetch(url, {
      method: 'POST', headers: {'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json'},
      body: JSON.stringify(['GET', 'pulse:report:v1'+(at?':'+at:'')]), signal: AbortSignal.timeout(7000),
    });
    if (!response.ok) throw new Error('Storage unavailable');
    const record = await response.json();
    if (record.error || !record.result) {
      res.setHeader('Cache-Control', 'no-store');
      return res.status(at ? 404 : 503).json({detail: at ? 'This live snapshot has expired. Return to Radar for current data.' : 'Live data is warming up.'});
    }
    const data = JSON.parse(record.result);
    const latest = Date.parse(data.health.latest_observed_at);
    const age = Math.max(0, (Date.now()-latest)/1000);
    data.health.age_seconds = Number.isFinite(age) ? age : null;
    data.health.status = age <= 900 ? 'live' : 'stale';
    res.setHeader('Cache-Control', 'public, s-maxage=60, stale-while-revalidate=60');
    return res.status(200).json(data);
  } catch {
    res.setHeader('Cache-Control', 'no-store');
    return res.status(503).json({detail: 'Live data is temporarily unavailable.'});
  }
}
