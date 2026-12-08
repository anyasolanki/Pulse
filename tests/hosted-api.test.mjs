import test from 'node:test';
import assert from 'node:assert/strict';
import handler from '../frontend/hosted-api/live.mjs';
function response(){return {statusCode:200,headers:{},setHeader(k,v){this.headers[k]=v},status(code){this.statusCode=code;return this},json(data){this.body=data;return this}}}
test('live API validates requests and keeps storage secrets server-side',async()=>{
  const original=globalThis.fetch;
  process.env.KV_REST_API_URL='https://storage.invalid';
  process.env.KV_REST_API_READ_ONLY_TOKEN='test-secret';
  try {
    globalThis.fetch=()=>{throw new Error('must not fetch')};
    let res=response();await handler({method:'POST',url:'/api/live'},res);assert.equal(res.statusCode,405);
    res=response();await handler({method:'GET',url:'/api/live?as_of=bad'},res);assert.equal(res.statusCode,400);
    globalThis.fetch=async(url,options)=>{
      assert.equal(options.headers.Authorization,'Bearer test-secret');
      assert.deepEqual(JSON.parse(options.body),['GET','pulse:report:v1']);
      return {ok:true,json:async()=>({result:JSON.stringify({health:{latest_observed_at:new Date().toISOString()}})})};
    };
    res=response();await handler({method:'GET',url:'/api/live'},res);assert.equal(res.body.health.status,'live');assert.ok(!JSON.stringify(res.body).includes('test-secret'));
    globalThis.fetch=async()=>({ok:true,json:async()=>({result:JSON.stringify({health:{latest_observed_at:'2000-01-01T00:00:00Z'}})})});
    res=response();await handler({method:'GET',url:'/api/live'},res);assert.equal(res.body.health.status,'stale');
    globalThis.fetch=async()=>({ok:true,json:async()=>({result:null})});
    res=response();await handler({method:'GET',url:'/api/live?as_of=2026-12-08T00%3A00%3A00%2B00%3A00'},res);assert.equal(res.statusCode,404);
    globalThis.fetch=async()=>{throw new Error('test-secret')};
    res=response();await handler({method:'GET',url:'/api/live'},res);assert.equal(res.statusCode,503);assert.ok(!JSON.stringify(res.body).includes('test-secret'));
  } finally {globalThis.fetch=original;delete process.env.KV_REST_API_URL;delete process.env.KV_REST_API_READ_ONLY_TOKEN}
});
