import fs from 'node:fs/promises';
import path from 'node:path';

export default async function handler(req,res){
  res.setHeader('Cache-Control','public, max-age=0, s-maxage=300, stale-while-revalidate=3600');
  try{
    const file=path.join(process.cwd(),'data','radar.json');
    const payload=JSON.parse(await fs.readFile(file,'utf8'));
    res.status(200).json(payload);
  }catch(error){
    res.status(500).json({error:'Radar data unavailable'});
  }
}
