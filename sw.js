/* 암훼리카노 비서실 — 네트워크 우선 + 오프라인 캐시
 *  - index.html / data.enc.json : 네트워크 우선 (암호문만 갱신하면 바로 최신)
 *  - 이미지·아이콘·manifest : 캐시 우선
 *  - 평문 data.json은 배포하지 않는다 (서버에는 data.enc.json만 있다)
 */
const CACHE = 'pickle-office-v6';
const VERSION = '6';
const PRECACHE = [
  './',
  './index.html',
  './styles.css?v=' + VERSION,
  './app.js?v=' + VERSION,
  './manifest.json',
  './data.enc.json',
  './assets/hero.png',
  './assets/icon.svg',
  './assets/icon-192.png',
  './assets/icon-512.png',
  './assets/icon-1024.png',
  './assets/apple-touch-icon.png',
  './robots.txt'
];

self.addEventListener('install', (event) => {
  // 새 판을 기다리지 않고 바로 활성화한다 (아이폰이 옛 캐시를 붙잡지 않도록)
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => Promise.all(PRECACHE.map((url) => cache.add(url).catch(() => null))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k.indexOf('pickle-office-') === 0 && k !== CACHE).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});

// 열린 탭이 새 판으로 넘어가라고 요청하면 즉시 활성화한다
self.addEventListener('message', (event) => {
  if (!event.data || event.data.type !== 'SKIP_WAITING') return;
  self.skipWaiting();
});

function isFresh(url) {
  return /\/(index\.html)?$/.test(url.pathname) || /\.(html|json)$/.test(url.pathname);
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  let url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;

  if (req.mode === 'navigate' || isFresh(url)) {
    // 네트워크 우선 — 캐시 키는 쿼리(?t=...)를 뺀 주소로 저장해 오프라인에서도 찾을 수 있게
    const key = url.origin + url.pathname;
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((cache) => cache.put(key, copy)).catch(() => {});
          }
          return res;
        })
        .catch(async () => {
          const hit = (await caches.match(key)) || (await caches.match(req));
          if (hit) return hit;
          if (req.mode === 'navigate') {
            return (await caches.match('./index.html')) || (await caches.match('./'));
          }
          return new Response('오프라인이라 불러오지 못했어요.', {
            status: 504,
            headers: { 'Content-Type': 'text/plain; charset=utf-8' }
          });
        })
    );
    return;
  }

  // 캐시 우선
  event.respondWith(
    caches.match(req).then((hit) => {
      if (hit) return hit;
      return fetch(req).then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => {});
        return res;
      });
    })
  );
});
