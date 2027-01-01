// Tiene una copia della pagina sul telefono: prima prova sempre la rete, così le novità arrivano subito;
// se la rete non c'è o tarda più di 4 secondi, apre la copia. I dati meteo non passano di qui.
const C='spaghi-2';
self.addEventListener('install',e=>e.waitUntil(caches.open(C).then(c=>c.add(new Request('./',{cache:'reload'}))).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x.startsWith('spaghi-')&&x!==C).map(x=>caches.delete(x)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
  const r=e.request,u=new URL(r.url);
  if(r.method!=='GET')return;
  if(r.mode==='navigate'&&u.origin===location.origin){
    const key=(u.pathname.match(/\/(regimi|verifiche)\.html$/)||[])[1];const pag=key?`./${key}.html`:'./';      // una copia per ogni pagina
    const net=fetch(u.href,{cache:'no-cache'}).then(async x=>{if(x.ok)await (await caches.open(C)).put(pag,x.clone());return x});
    e.waitUntil(net.catch(()=>{}));
    e.respondWith((async()=>{
      const old=await caches.match(pag,{cacheName:C});
      if(!old)return net;
      const late=new Promise(ok=>setTimeout(ok,4000));
      const x=await Promise.race([net.catch(()=>null),late]);
      return x&&x.ok?x:old;
    })());
  }else if(/^fonts\.(googleapis|gstatic)\.com$/.test(u.hostname)){
    e.respondWith(caches.match(r,{cacheName:C}).then(o=>o||fetch(r).then(async x=>{if(x.ok)await (await caches.open(C)).put(r,x.clone());return x})));
  }
});
