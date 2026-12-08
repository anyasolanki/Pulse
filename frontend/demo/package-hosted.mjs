import {copyFile, mkdir} from 'node:fs/promises';
await mkdir('dist-demo/api', {recursive:true});
await copyFile('vercel.demo.json','dist-demo/vercel.json');
await copyFile('hosted-api/live.mjs','dist-demo/api/live.mjs');
