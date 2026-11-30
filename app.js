/* 암훼리카노 비서실 — data.json 기반 대시보드 */
(function () {
  'use strict';

  var ENC_URL = './data.enc.json';
  var LS_PASS = 'pickle_office_pass_v1';
  var LS_DONE = 'pickle-office.done.v1';
  var LS_LEGACY_DATA = 'pickle-office.data.v1';
  var DEFAULT_GREETING = '승우 님, 오늘도 제가 챙겨둘게요';
  var REFRESH_MS = 5 * 60 * 1000;
  var CHIP_LIMIT = 4;

  var state = {
    data: null,
    pass: null,        /* 이번 화면에서만 들고 있는 비밀번호 (복호화용) */
    env: null,         /* 마지막으로 받은 data.enc.json */
    locked: true,
    tab: 'all',
    query: '',
    done: new Set(),
    open: new Set(),
    fetchedAt: 0,
    searching: false,
    loading: false
  };

  var el = function (id) { return document.getElementById(id); };
  var sectionsEl, tabsEl, chipsEl, searchEl, clearBtn, emptyEl, noteEl, bannerEl, bannerText;

  /* ---------- storage ---------- */
  function readJSON(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) { return fallback; }
  }
  function writeJSON(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private mode */ }
  }
  function loadDone() {
    var saved = readJSON(LS_DONE, []);
    return new Set(Array.isArray(saved) ? saved : []);
  }
  function saveDone() { writeJSON(LS_DONE, Array.from(state.done)); }

  /* ---------- 시간순 정렬 ---------- */
  /* data.json 항목의 sortAt(예: "2026-12-01T08:00")을 읽어 이른 순으로 세운다.
     sortAt이 없거나 읽을 수 없으면 맨 뒤로 보낸다. 값이 같으면 원래 순서를 지킨다. */
  function sortAtTime(item) {
    if (!item || typeof item.sortAt !== 'string' || !item.sortAt) return Infinity;
    var t = Date.parse(item.sortAt);
    return isNaN(t) ? Infinity : t;
  }
  function sortByTime(list) {
    if (!Array.isArray(list)) return [];
    return list.slice().sort(function (a, b) {
      var ta = sortAtTime(a);
      var tb = sortAtTime(b);
      if (ta === tb) return 0;
      return ta < tb ? -1 : 1;
    });
  }

  /* ---------- 완료 항목은 아래로 ---------- */
  /* 끝난 일(tone: "done")이거나 승우 님이 체크한 항목은 섹션 맨 아래로 내린다.
     미완료끼리·완료끼리는 각각 sortAt 이른 순서를 지킨다. */
  function isComplete(item) {
    if (!item) return false;
    return item.tone === 'done' || state.done.has(item.id);
  }
  function sortForList(list) {
    var pending = [];
    var done = [];
    sortByTime(list).forEach(function (item) {
      (isComplete(item) ? done : pending).push(item);
    });
    return pending.concat(done);
  }

  /* 이미 그려진 목록도 같은 규칙으로 다시 세운다 (체크 토글 시 사용). */
  function compareNodes(a, b) {
    var da = a.dataset.done === '1' ? 1 : 0;
    var db = b.dataset.done === '1' ? 1 : 0;
    if (da !== db) return da - db;
    var ta = sortAtTime({ sortAt: a.dataset.sortAt });
    var tb = sortAtTime({ sortAt: b.dataset.sortAt });
    if (ta !== tb) return ta < tb ? -1 : 1;
    /* 시간이 같거나 없으면 data.json에 적힌 순서를 지킨다 */
    var ia = Number(a.dataset.idx);
    var ib = Number(b.dataset.idx);
    if (isNaN(ia)) ia = Infinity;
    if (isNaN(ib)) ib = Infinity;
    if (ia === ib) return 0;
    return ia < ib ? -1 : 1;
  }
  function reorderList(listEl) {
    if (!listEl) return;
    var nodes = Array.prototype.slice.call(listEl.children).filter(function (n) {
      return n.classList.contains('item');
    });
    if (nodes.length < 2) return;

    var before = new Map();
    nodes.forEach(function (n) {
      var r = n.getBoundingClientRect();
      before.set(n, r.height > 0 ? r.top : null);
    });

    nodes.slice().sort(compareNodes).forEach(function (n) { listEl.appendChild(n); });

    /* 부드럽게 내려가도록 위치 차이만큼 되돌린 뒤 옮긴다 (FLIP) */
    nodes.forEach(function (n) {
      var from = before.get(n);
      if (from == null) return;
      var dy = from - n.getBoundingClientRect().top;
      if (!Math.round(dy)) return;
      n.classList.add('moving');
      n.style.transition = 'none';
      n.style.transform = 'translateY(' + dy + 'px)';
      window.requestAnimationFrame(function () {
        n.style.transition = 'transform .32s cubic-bezier(.22,.61,.36,1)';
        n.style.transform = '';
        window.setTimeout(function () {
          n.style.transition = '';
          n.style.transform = '';
          n.classList.remove('moving');
        }, 360);
      });
    });
  }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /* ================= 잠금 (AES-256-GCM) =================
     서버에는 data.enc.json(암호문)만 올라간다. 브라우저에서 비밀번호로
     PBKDF2-SHA256(300,000회) → 256bit 키를 만들어 AES-256-GCM을 그 자리에서 푼다.
     풀기 전에는 일정·할 일이 DOM에 아예 그려지지 않는다. */

  var lockEl, lockFormEl, lockPassEl, lockRememberEl, lockSubmitEl, lockErrorEl, appRootEl;
  var envelopeFetch = null;

  function b64ToBytes(b64) {
    var bin = atob(String(b64 || ''));
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function decryptEnvelope(env, password) {
    if (!env || Number(env.v) !== 1 || env.alg !== 'AES-256-GCM' || !env.salt || !env.iv || !env.ct) {
      return Promise.reject(new Error('bad-envelope'));
    }
    var subtle = window.crypto && window.crypto.subtle;
    if (!subtle) return Promise.reject(new Error('no-webcrypto'));
    var encoded = new TextEncoder().encode(password);
    var iterations = Number(env.iter) || 300000;
    return subtle.importKey('raw', encoded, { name: 'PBKDF2' }, false, ['deriveKey'])
      .then(function (base) {
        return subtle.deriveKey(
          { name: 'PBKDF2', salt: b64ToBytes(env.salt), iterations: iterations, hash: 'SHA-256' },
          base, { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
      })
      .then(function (key) {
        return subtle.decrypt(
          { name: 'AES-GCM', iv: b64ToBytes(env.iv), tagLength: 128 },
          key, b64ToBytes(env.ct));
      })
      .then(function (plain) { return JSON.parse(new TextDecoder().decode(plain)); });
  }

  /* 암호문은 늘 네트워크에서 새로 받는다 (오프라인일 때만 서비스워커 캐시) */
  function fetchEnvelope() {
    if (envelopeFetch) return envelopeFetch;
    envelopeFetch = fetch(ENC_URL + '?t=' + Date.now(), { cache: 'no-store' })
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (env) {
        envelopeFetch = null;
        state.env = env;
        return env;
      })
      .catch(function (err) {
        envelopeFetch = null;
        throw err;
      });
    return envelopeFetch;
  }

  function storedPass() {
    try { return localStorage.getItem(LS_PASS) || ''; } catch (e) { return ''; }
  }
  function savePass(value) {
    try { localStorage.setItem(LS_PASS, value); } catch (e) { /* private mode */ }
  }
  function forgetPass() {
    try { localStorage.removeItem(LS_PASS); } catch (e) { /* private mode */ }
  }
  function dropLegacyPlaintext() {
    /* 예전 판은 평문 data.json을 localStorage에 캐시했다 — 남아 있으면 지운다 */
    try { localStorage.removeItem(LS_LEGACY_DATA); } catch (e) { /* private mode */ }
  }

  /* 연결 문제와 비밀번호 불일치를 나눠서 안내하기 위한 구분 */
  function isNetworkError(err) {
    var msg = String((err && err.message) || err || '');
    return /^HTTP\b|Failed to fetch|NetworkError|no-webcrypto|bad-envelope/i.test(msg);
  }

  function setLockError(message) {
    if (!lockErrorEl) return;
    if (!message) {
      lockErrorEl.textContent = '';
      lockErrorEl.hidden = true;
      return;
    }
    lockErrorEl.textContent = message;
    lockErrorEl.hidden = false;
  }

  function shakeLock() {
    if (!lockEl) return;
    lockEl.classList.remove('shake');
    void lockEl.offsetWidth;
    lockEl.classList.add('shake');
    window.setTimeout(function () { lockEl.classList.remove('shake'); }, 420);
  }

  function setLockBusy(on) {
    if (lockPassEl) lockPassEl.readOnly = !!on;
    if (lockSubmitEl) {
      lockSubmitEl.disabled = !!on;
      lockSubmitEl.setAttribute('aria-busy', on ? 'true' : 'false');
      lockSubmitEl.textContent = on ? '여는 중…' : '열기';
    }
  }

  /* 잠그거나 다시 잠글 때 대시보드 내용을 통째로 지운다 (DOM에 일정·할 일이 남지 않게) */
  function wipeDashboard() {
    ['sections', 'tabs', 'chips'].forEach(function (id) {
      var node = document.getElementById(id);
      if (node) node.innerHTML = '';
    });
    var note = document.getElementById('resultNote');
    if (note) { note.hidden = true; note.textContent = ''; }
    var empty = document.getElementById('empty');
    if (empty) empty.hidden = true;
    var summary = document.getElementById('heroSummary');
    if (summary) summary.textContent = '';
    var greeting = document.getElementById('heroGreeting');
    if (greeting) greeting.textContent = DEFAULT_GREETING;
    var updated = document.getElementById('heroUpdated');
    if (updated) updated.textContent = '불러오는 중…';
    var banner = document.getElementById('banner');
    if (banner) banner.hidden = true;
    var search = document.getElementById('searchInput');
    if (search) search.value = '';
    var clear = document.getElementById('clearBtn');
    if (clear) clear.hidden = true;
  }

  function showLock(opts) {
    opts = opts || {};
    state.locked = true;
    state.data = null;
    state.pass = null;
    state.env = null;
    state.fetchedAt = 0;
    state.tab = 'all';
    state.query = '';
    state.open = new Set();
    state.loading = false;
    wipeDashboard();
    if (appRootEl) appRootEl.hidden = true;
    if (lockEl) lockEl.hidden = false;
    setLockError('');
    setLockBusy(false);
    if (lockPassEl) lockPassEl.value = '';
    if (opts.focus && lockPassEl) {
      try { lockPassEl.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
    }
    window.scrollTo(0, 0);
  }

  /* 잠금을 열었을 때 — remember(true/false)를 주면 저장 규칙을 바꾸고, 생략하면 그대로 둔다 */
  function applyUnlocked(data, password, remember) {
    if (!data || !Array.isArray(data.sections)) throw new Error('bad data');
    state.data = data;
    state.pass = password;
    state.locked = false;
    state.fetchedAt = Date.now();
    state.done = loadDone();
    if (remember === true) savePass(password);
    else if (remember === false) forgetPass();
    if (lockEl) lockEl.hidden = true;
    setLockError('');
    setLockBusy(false);
    if (lockPassEl) lockPassEl.value = '';
    if (appRootEl) appRootEl.hidden = false;
    hideBanner();
    renderAll();
  }

  function tryPassword(password) {
    var pw = String(password == null ? '' : password);
    if (!pw) {
      setLockError('비밀번호를 입력해 주세요.');
      shakeLock();
      return Promise.resolve(false);
    }
    setLockError('');
    setLockBusy(true);
    return (state.env ? Promise.resolve(state.env) : fetchEnvelope())
      .then(function (env) { return decryptEnvelope(env, pw); })
      .then(function (data) {
        applyUnlocked(data, pw, lockRememberEl ? lockRememberEl.checked : true);
        return true;
      })
      .catch(function (err) {
        setLockBusy(false);
        if (lockPassEl) {
          lockPassEl.value = '';
          try { lockPassEl.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
        }
        shakeLock();
        setLockError(isNetworkError(err)
          ? '암호화된 데이터를 못 불러왔어요. 연결을 확인하고 다시 시도해 주세요.'
          : '비밀번호가 맞지 않아요. 다시 확인해 주세요.');
        return false;
      });
  }

  function lockNow() {
    forgetPass();
    showLock({ focus: false });
  }

  /* 첫 화면: 기억해 둔 비밀번호가 있으면 조용히 열고, 없으면 잠금 화면을 보여 준다 */
  function bootLock() {
    appRootEl = el('appRoot');
    lockEl = el('lockScreen');
    lockFormEl = el('lockForm');
    lockPassEl = el('lockPass');
    lockRememberEl = el('lockRemember');
    lockSubmitEl = el('lockSubmit');
    lockErrorEl = el('lockError');

    if (lockFormEl) {
      lockFormEl.addEventListener('submit', function (ev) {
        ev.preventDefault();
        if (lockSubmitEl && lockSubmitEl.disabled) return;
        tryPassword(lockPassEl ? lockPassEl.value : '');
      });
    }

    var saved = storedPass();
    if (!saved) {
      showLock({ focus: false });
      fetchEnvelope().catch(function () { /* 입력할 때 다시 시도한다 */ });
      return;
    }

    if (lockEl) lockEl.hidden = false;
    if (appRootEl) appRootEl.hidden = true;
    setLockBusy(true);
    fetchEnvelope()
      .then(function (env) { return decryptEnvelope(env, saved); })
      .then(function (data) { applyUnlocked(data, saved, undefined); })
      .catch(function (err) {
        setLockBusy(false);
        if (!isNetworkError(err)) forgetPass();   /* 비밀번호가 바뀐 경우에만 지운다 */
        showLock({ focus: false });
      });
  }

  /* ---------- data ---------- */
  function showBanner(message, withRetry) {
    if (!bannerEl) return;
    bannerText.textContent = message;
    el('bannerRetry').hidden = !withRetry;
    bannerEl.hidden = false;
  }
  function hideBanner() { if (bannerEl) bannerEl.hidden = true; }

  function setBusy(on) {
    ['refreshBtn', 'heroUpdatedBtn'].forEach(function (id) {
      var node = el(id);
      if (!node) return;
      node.classList.toggle('spin', on);
      node.setAttribute('aria-busy', on ? 'true' : 'false');
    });
  }

  /* 새로고침 버튼·업데이트 배지가 함께 쓰는 길 — data.json을 캐시 없이 다시 받고,
     서비스워커도 새 판이 있는지 확인한다. */
  function checkServiceWorkerUpdate() {
    if (!('serviceWorker' in navigator)) return;
    try {
      navigator.serviceWorker.getRegistration()
        .then(function (reg) { if (reg) return reg.update(); })
        .catch(function () { /* 오프라인이어도 괜찮아요 */ });
    } catch (e) { /* 미지원 */ }
  }
  function refresh() {
    if (state.locked || !state.pass) return Promise.resolve();
    if (state.loading) return Promise.resolve();
    checkServiceWorkerUpdate();
    return loadData(true);
  }

  /* data.enc.json을 새로 받아 지금 비밀번호로 다시 푼다 */
  function loadData(manual) {
    if (state.locked || !state.pass) return Promise.resolve();
    if (manual) setBusy(true);
    state.loading = true;

    return fetchEnvelope()
      .then(function (env) { return decryptEnvelope(env, state.pass); })
      .then(function (json) {
        applyUnlocked(json, state.pass, undefined);
      })
      .catch(function (err) {
        if (isNetworkError(err)) {
          if (state.data) showBanner('최신 데이터를 못 불러와서, 지금 화면을 그대로 보여 드려요.', true);
          else showBanner('데이터를 못 불러왔어요. 연결을 확인하고 다시 시도해 주세요.', true);
          return;
        }
        /* 비밀번호가 바뀌어 더는 풀 수 없다 — 다시 잠그고 물어본다 */
        forgetPass();
        showLock({ focus: true });
        setLockError('비밀번호가 바뀐 것 같아요. 새 비밀번호를 입력해 주세요.');
      })
      .then(function () {
        state.loading = false;
        setBusy(false);
      });
  }

  /* ---------- render ---------- */
  function renderHero() {
    var meta = state.data.meta || {};
    if (meta.greeting) el('heroGreeting').textContent = meta.greeting;
    if (meta.summary) el('heroSummary').textContent = meta.summary;
    el('heroUpdated').textContent = meta.updatedAt
      ? '마지막 업데이트 ' + meta.updatedAt
      : '방금 업데이트';
  }

  /* ---------- 상단 빠른 칩 ---------- */
  /* 칩은 "지금 챙길 것"만 남긴다.
     - 가리키는 항목이 끝났으면(tone:"done" 또는 승우 님이 체크) 칩을 감춘다.
     - 후보 = data.json의 quickChips + list 섹션에서 sortAt이 있는 미완료 항목(중복 제외).
     - 후보를 sortAt 이른 순서로 세워 앞에서부터 CHIP_LIMIT개까지 보여 줘서,
       하나를 완료하면 다음 일정·배송이 뒤에서 이어 나온다. */
  function itemIndex() {
    var map = {};
    (state.data.sections || []).forEach(function (sec) {
      (sec.items || []).forEach(function (item) {
        if (item && item.id) map[item.id] = item;
      });
    });
    return map;
  }

  /* 일정·감시 항목에서 칩을 자동으로 만들 때 쓰는 짧은 문구 */
  function chipLabelOf(item) {
    if (!item) return '';
    if (item.chipLabel) return item.chipLabel;
    if (item.badge) return item.badge + ' ' + (item.title || '');
    return item.title || '';
  }

  function chipCandidates() {
    var byId = itemIndex();
    var out = [];
    var seen = {};

    function push(itemId, emoji, label, sortAt) {
      if (!itemId || seen[itemId]) return;
      var item = byId[itemId];
      if (item && isComplete(item)) return;   /* 끝난 일은 칩에 올리지 않는다 */
      seen[itemId] = true;
      out.push({
        itemId: itemId,
        emoji: emoji || (item && item.emoji) || '•',
        label: label || chipLabelOf(item),
        sortAt: sortAt || (item && item.sortAt) || ''
      });
    }

    /* 1) data.json에 적어 둔 칩 — 문구·이모지를 그대로 쓴다 */
    (state.data.quickChips || []).forEach(function (chip) {
      if (!chip || !chip.itemId) return;
      push(chip.itemId, chip.emoji, chip.label, chip.sortAt);
    });
    /* 2) 일정·감시 섹션에서 sortAt이 있는 나머지 항목을 이어 붙인다 */
    (state.data.sections || []).forEach(function (sec) {
      if (sec.layout === 'tiles') return;
      (sec.items || []).forEach(function (item) {
        if (!item || !item.id || !item.sortAt) return;
        push(item.id, item.emoji, chipLabelOf(item), item.sortAt);
      });
    });

    return sortByTime(out).slice(0, CHIP_LIMIT);
  }

  function fillChip(node, chip) {
    node.dataset.jump = chip.itemId || '';
    var emojiEl = node.querySelector('.chip-emoji');
    var labelEl = node.querySelector('.chip-label');
    if (emojiEl) emojiEl.textContent = chip.emoji || '•';
    if (labelEl) labelEl.textContent = chip.label || '';
    node.setAttribute('aria-label', (chip.label || '바로 가기'));
  }

  function buildChip(chip) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'chip';
    b.innerHTML = '<span class="chip-emoji" aria-hidden="true"></span>' +
      '<span class="chip-label"></span>';
    fillChip(b, chip);
    b.addEventListener('click', function () { jumpTo(chip.itemId); });
    return b;
  }

  /* 칩이 빠질 때는 너비를 줄이며 자리를 비워서, 남는 칩이 부드럽게 미끄러진다 */
  function leaveChip(node) {
    var w = node.getBoundingClientRect().width;
    node.classList.add('leaving');
    node.disabled = true;
    node.style.width = w + 'px';
    void node.offsetWidth;
    node.style.width = '0px';
    node.style.opacity = '0';
    node.style.paddingLeft = '0px';
    node.style.paddingRight = '0px';
    node.style.borderWidth = '0px';
    node.style.transform = 'scale(.9)';
    node.style.marginRight = '-8px';   /* 칩 사이 간격도 함께 줄인다 */
    window.setTimeout(function () {
      if (node.parentNode) node.parentNode.removeChild(node);
      if (!chipsEl.querySelector('.chip')) chipsEl.hidden = true;
    }, 280);
  }

  function renderChips() {
    if (!chipsEl || !state.data) return;
    var wanted = chipCandidates();
    var keep = {};
    wanted.forEach(function (chip) { keep[chip.itemId] = true; });

    /* 끝난 항목의 칩은 지우지 않고 제자리에서 줄어들며 사라진다 */
    Array.prototype.slice.call(chipsEl.children).forEach(function (node) {
      if (!node.classList || !node.classList.contains('chip')) return;
      if (node.classList.contains('leaving')) return;
      if (keep[node.dataset.jump || '']) return;
      leaveChip(node);
    });

    var have = {};
    Array.prototype.slice.call(chipsEl.children).forEach(function (node) {
      if (!node.classList) return;
      if (node.classList.contains('chip') && !node.classList.contains('leaving')) {
        have[node.dataset.jump || ''] = node;
      }
    });

    /* 남는 칩은 순서를 지키고, 새 칩은 제자리에 끼워 넣으며 나타난다 */
    var cursor = chipsEl.firstChild;
    wanted.forEach(function (chip) {
      var node = have[chip.itemId];
      var isNew = !node;
      if (isNew) {
        node = buildChip(chip);
        node.classList.add('entering');
      } else {
        fillChip(node, chip);
      }

      while (cursor && cursor !== node && (!cursor.classList || cursor.classList.contains('leaving'))) {
        cursor = cursor.nextSibling;   /* 사라지는 칩은 그 자리에 둔다 */
      }
      if (cursor === node) {
        cursor = node.nextSibling;
      } else if (cursor) {
        chipsEl.insertBefore(node, cursor);
      } else {
        chipsEl.appendChild(node);
      }

      if (isNew) {
        window.requestAnimationFrame(function () {
          window.requestAnimationFrame(function () { node.classList.remove('entering'); });
        });
      }
    });

    if (chipsEl.querySelector('.chip:not(.leaving)')) chipsEl.hidden = false;
    else if (!chipsEl.querySelector('.chip')) chipsEl.hidden = true;
  }

  function countOf(section) {
    return Array.isArray(section.items) ? section.items.length : 0;
  }

  function renderTabs() {
    var total = state.data.sections.reduce(function (n, s) { return n + countOf(s); }, 0);
    tabsEl.innerHTML = '';
    var list = [{ id: 'all', tab: '전체', emoji: '', count: total }].concat(
      state.data.sections.map(function (s) {
        return { id: s.id, tab: s.tab || s.title, emoji: s.emoji || '', count: countOf(s) };
      })
    );
    list.forEach(function (t) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'tab';
      b.dataset.tab = t.id;
      b.setAttribute('role', 'tab');
      b.setAttribute('aria-selected', t.id === state.tab ? 'true' : 'false');
      b.innerHTML = (t.emoji ? '<span aria-hidden="true">' + esc(t.emoji) + '</span>' : '') +
        '<span>' + esc(t.tab) + '</span><span class="tab-count">' + t.count + '</span>';
      b.addEventListener('click', function () { setTab(t.id); });
      tabsEl.appendChild(b);
    });
  }

  function checkIcon() {
    return '<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">' +
      '<path d="M5.5 12.5l4.2 4.2L18.5 8" fill="none" stroke="#fff" stroke-width="2.6" ' +
      'stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }
  function chevIcon() {
    return '<svg class="chev" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">' +
      '<path d="M6 9.5l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.2" ' +
      'stroke-linecap="round" stroke-linejoin="round"/></svg>';
  }

  function buildItem(section, item, idx) {
    var art = document.createElement('article');
    art.className = 'item';
    art.dataset.itemId = item.id;
    art.dataset.section = section.id;
    art.dataset.idx = idx == null ? '' : String(idx);
    art.dataset.sortAt = item.sortAt || '';
    art.dataset.toneDone = item.tone === 'done' ? '1' : '0';
    art.dataset.done = isComplete(item) ? '1' : '0';
    if (state.done.has(item.id)) art.classList.add('done');
    if (state.open.has(item.id)) art.classList.add('open');

    var head = document.createElement('div');
    head.className = 'item-head';

    if (item.checkable) {
      var check = document.createElement('button');
      check.type = 'button';
      check.className = 'check' + (state.done.has(item.id) ? ' on' : '');
      check.setAttribute('role', 'checkbox');
      check.setAttribute('aria-checked', state.done.has(item.id) ? 'true' : 'false');
      check.setAttribute('aria-label', (item.title || '항목') + ' 완료 표시');
      check.innerHTML = checkIcon();
      check.addEventListener('click', function (ev) {
        ev.stopPropagation();
        toggleDone(item.id, art, check);
      });
      head.appendChild(check);
    }

    var toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'head-toggle';
    toggle.setAttribute('aria-expanded', state.open.has(item.id) ? 'true' : 'false');
    toggle.setAttribute('aria-controls', 'body-' + item.id);

    var badge = item.badge
      ? '<span class="badge tone-' + esc(item.tone || 'wait') + '">' + esc(item.badge) + '</span>'
      : '';

    toggle.innerHTML =
      '<span class="item-emoji" aria-hidden="true">' + esc(item.emoji || '•') + '</span>' +
      '<span class="item-main">' +
        '<span class="item-title">' + esc(item.title || '') + '</span>' +
        (item.meta ? '<span class="item-meta">' + esc(item.meta) + '</span>' : '') +
      '</span>' +
      '<span class="item-side">' + badge + chevIcon() + '</span>';

    toggle.addEventListener('click', function () { toggleOpen(item.id, art, toggle); });
    head.appendChild(toggle);
    art.appendChild(head);

    var body = document.createElement('div');
    body.className = 'item-body';
    body.id = 'body-' + item.id;

    var inner = '<div class="item-body-inner"><div class="item-body-pad">';
    if (item.detail) inner += '<p class="detail">' + esc(item.detail) + '</p>';
    if (Array.isArray(item.bullets) && item.bullets.length) {
      inner += '<ul class="bullets">' + item.bullets.map(function (b) {
        return '<li>' + esc(b) + '</li>';
      }).join('') + '</ul>';
    }
    if (Array.isArray(item.links) && item.links.length) {
      inner += '<div class="links">' + item.links.map(function (l) {
        return '<a class="link-btn" href="' + esc(l.url) + '" target="_blank" rel="noopener noreferrer">' +
          esc(l.label) + '<span class="arr" aria-hidden="true">↗</span></a>';
      }).join('') + '</div>';
    }
    inner += '</div></div>';
    body.innerHTML = inner;
    art.appendChild(body);

    art.dataset.hay = [
      item.title, item.meta, item.badge, item.detail,
      (item.bullets || []).join(' '),
      (item.links || []).map(function (l) { return l.label; }).join(' '),
      section.title, section.tab
    ].join(' ').toLowerCase();

    return art;
  }

  function buildTile(section, item) {
    var a = document.createElement('a');
    a.className = 'tile';
    a.href = item.url || '#';
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.dataset.itemId = item.id;
    a.dataset.section = section.id;
    a.innerHTML =
      '<span class="tile-emoji" aria-hidden="true">' + esc(item.emoji || '📱') + '</span>' +
      '<span class="tile-title">' + esc(item.title || '') + '</span>' +
      (item.meta ? '<span class="tile-meta">' + esc(item.meta) + '</span>' : '');
    a.dataset.hay = [item.title, item.meta, section.title, section.tab].join(' ').toLowerCase();
    return a;
  }

  function renderSections() {
    sectionsEl.innerHTML = '';
    state.data.sections.forEach(function (section) {
      var sec = document.createElement('section');
      sec.className = 'section';
      sec.dataset.section = section.id;

      var head = document.createElement('div');
      head.className = 'section-head';
      head.innerHTML =
        '<span class="section-emoji" aria-hidden="true">' + esc(section.emoji || '•') + '</span>' +
        '<span class="section-title-wrap">' +
          '<span class="section-title">' + esc(section.title || '') +
            '<span class="section-count">' + countOf(section) + '</span></span>' +
          (section.subtitle ? '<span class="section-sub">' + esc(section.subtitle) + '</span>' : '') +
        '</span>';
      sec.appendChild(head);

      if (section.layout === 'tiles') {
        var grid = document.createElement('div');
        grid.className = 'tiles';
        (section.items || []).forEach(function (item) { grid.appendChild(buildTile(section, item)); });
        sec.appendChild(grid);
      } else {
        /* 목록은 sortAt 이른 순서로 그리고(완료된 항목은 맨 아래), data.json에 적힌 순서는 따르지 않는다 */
        var list = document.createElement('div');
        list.className = 'list';
        var orderOf = {};
        (section.items || []).forEach(function (item, i) { orderOf[item.id] = i; });
        sortForList(section.items).forEach(function (item) {
          list.appendChild(buildItem(section, item, orderOf[item.id]));
        });
        sec.appendChild(list);
      }
      sectionsEl.appendChild(sec);
    });
  }

  function renderAll() {
    if (!state.data) return;
    renderHero();
    renderChips();
    renderTabs();
    renderSections();
    applyFilter();
  }

  /* ---------- state changes ---------- */
  function toggleDone(id, art, check) {
    if (state.done.has(id)) {
      state.done.delete(id);
      art.classList.remove('done');
      check.classList.remove('on');
      check.setAttribute('aria-checked', 'false');
    } else {
      state.done.add(id);
      art.classList.add('done');
      check.classList.add('on');
      check.setAttribute('aria-checked', 'true');
    }
    art.dataset.done = state.done.has(id) || art.dataset.toneDone === '1' ? '1' : '0';
    saveDone();
    reorderList(art.parentNode);
    renderChips();   /* 완료한 항목의 칩은 바로 사라지고 다음 일정이 이어 붙는다 */
  }

  function toggleOpen(id, art, toggle) {
    if (state.open.has(id)) {
      state.open.delete(id);
      art.classList.remove('open');
      if (toggle) toggle.setAttribute('aria-expanded', 'false');
    } else {
      state.open.add(id);
      art.classList.add('open');
      if (toggle) toggle.setAttribute('aria-expanded', 'true');
    }
  }

  function setTab(id) {
    state.tab = id;
    Array.prototype.forEach.call(tabsEl.querySelectorAll('.tab'), function (b) {
      b.setAttribute('aria-selected', b.dataset.tab === id ? 'true' : 'false');
    });
    applyFilter();
    var top = sectionsEl.getBoundingClientRect().top + window.pageYOffset;
    if (window.pageYOffset > top - 40) {
      window.scrollTo({ top: Math.max(top - 120, 0), behavior: 'smooth' });
    }
  }

  function setQuery(value) {
    state.query = value;
    if (clearBtn) clearBtn.hidden = !value;
    applyFilter();
  }

  function jumpTo(itemId) {
    if (!itemId) return;
    state.tab = 'all';
    state.query = '';
    if (searchEl) searchEl.value = '';
    if (clearBtn) clearBtn.hidden = true;
    Array.prototype.forEach.call(tabsEl.querySelectorAll('.tab'), function (b) {
      b.setAttribute('aria-selected', b.dataset.tab === 'all' ? 'true' : 'false');
    });
    applyFilter();

    var node = sectionsEl.querySelector('[data-item-id="' + itemId.replace(/"/g, '\\"') + '"]');
    if (!node) return;
    if (node.classList.contains('item') && !node.classList.contains('open')) {
      var btn = node.querySelector('.head-toggle');
      toggleOpen(itemId, node, btn);
    }
    node.scrollIntoView({ behavior: 'smooth', block: 'center' });
    node.classList.remove('flash');
    void node.offsetWidth;
    node.classList.add('flash');
  }

  function applyFilter() {
    var q = state.query.trim().toLowerCase();
    var shown = 0;

    Array.prototype.forEach.call(sectionsEl.querySelectorAll('.section'), function (sec) {
      var visible = 0;
      var tabMatch = state.tab === 'all' || state.tab === sec.dataset.section;
      Array.prototype.forEach.call(sec.querySelectorAll('[data-item-id]'), function (node) {
        var textMatch = !q || (node.dataset.hay || '').indexOf(q) !== -1;
        var show = q ? textMatch : (tabMatch && textMatch);
        node.classList.toggle('hidden', !show);
        if (show) visible += 1;
      });
      sec.classList.toggle('hidden', visible === 0);
      shown += visible;
    });

    if (emptyEl) emptyEl.hidden = shown !== 0;
    if (noteEl) {
      if (q) {
        noteEl.hidden = false;
        noteEl.textContent = '전체에서 ' + shown + '건 찾았어요';
      } else {
        noteEl.hidden = true;
      }
    }
  }

  /* ---------- boot ---------- */
  function bind() {
    sectionsEl = el('sections');
    tabsEl = el('tabs');
    chipsEl = el('chips');
    searchEl = el('searchInput');
    clearBtn = el('clearBtn');
    emptyEl = el('empty');
    noteEl = el('resultNote');
    bannerEl = el('banner');
    bannerText = el('bannerText');

    if (searchEl) {
      searchEl.addEventListener('input', function () { setQuery(searchEl.value); });
      searchEl.addEventListener('search', function () { setQuery(searchEl.value); });
    }
    if (clearBtn) {
      clearBtn.addEventListener('click', function () {
        searchEl.value = '';
        setQuery('');
        searchEl.focus();
      });
    }
    if (emptyEl) {
      el('resetFilterBtn').addEventListener('click', function () {
        searchEl.value = '';
        setQuery('');
        setTab('all');
      });
    }
    el('refreshBtn').addEventListener('click', function () { refresh(); });
    el('heroUpdatedBtn').addEventListener('click', function () { refresh(); });
    el('bannerRetry').addEventListener('click', function () { refresh(); });
    ['lockBtnTop', 'lockBtnFoot'].forEach(function (id) {
      var node = el(id);
      if (node) node.addEventListener('click', function () { lockNow(); });
    });
    el('clearDoneBtn').addEventListener('click', function () {
      state.done.clear();
      saveDone();
      Array.prototype.forEach.call(sectionsEl.querySelectorAll('.item.done'), function (art) {
        art.classList.remove('done');
        art.dataset.done = art.dataset.toneDone === '1' ? '1' : '0';
        var c = art.querySelector('.check');
        if (c) { c.classList.remove('on'); c.setAttribute('aria-checked', 'false'); }
      });
      Array.prototype.forEach.call(sectionsEl.querySelectorAll('.list'), reorderList);
      renderChips();
      showBanner('완료 표시를 모두 지웠어요.', false);
      window.setTimeout(hideBanner, 2600);
    });

    document.addEventListener('visibilitychange', function () {
      if (state.locked || !state.pass) return;
      if (document.visibilityState === 'visible' && Date.now() - state.fetchedAt > REFRESH_MS) {
        loadData(false);
      }
    });
  }

  function registerSW() {
    if (!('serviceWorker' in navigator)) return;
    /* 첫 설치 때는 그대로, 새 판으로 바뀔 때만 딱 한 번 다시 그린다 */
    var hadController = !!navigator.serviceWorker.controller;
    var switched = false;
    navigator.serviceWorker.addEventListener('controllerchange', function () {
      if (!hadController || switched) return;
      switched = true;
      window.location.reload();
    });
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('./sw.js').catch(function () { /* offline ok */ });
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    state.done = loadDone();
    bind();
    registerSW();
    dropLegacyPlaintext();   /* 예전 판이 남긴 평문 캐시 정리 */
    bootLock();
  });
})();
