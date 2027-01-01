(function () {
  'use strict';

  var data = window.PROMPTED_DATA;
  var PAGE_SIZE = 24;

  function $(id) { return document.getElementById(id); }
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }
  function safeUrl(url) {
    return /^https?:\/\//i.test(String(url || '')) ? String(url) : '#';
  }
  function icon(name) {
    return '<svg class="ico" aria-hidden="true"><use href="#i-' + name + '"></use></svg>';
  }
  function fmtLikes(n) {
    return Number(n).toLocaleString('en-US');
  }
  function normalize(text) {
    return String(text || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  }
  function prefersReduced() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }
  var toastTimer = null;
  function showToast(message) {
    var toast = $('toast');
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add('is-visible');
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () { toast.classList.remove('is-visible'); }, 4200);
  }

  function fatal(message) {
    console.error(message);
    var grid = $('worldsGrid'), empty = $('emptyState'), count = $('resultCount');
    if (grid) grid.hidden = true;
    if (count) count.textContent = 'Catalogue unavailable';
    if (empty) {
      empty.hidden = false;
      var title = $('emptyTitle'), text = empty.querySelector('p'), btn = $('emptyClear');
      if (title) title.textContent = "The catalogue couldn't load.";
      if (text) text.textContent = 'Open index.html from the prompted folder so data/site.js can load, then reload the page.';
      if (btn) btn.hidden = true;
    }
  }

  if (!data || !Array.isArray(data.games)) {
    fatal('Prompted: window.PROMPTED_DATA is missing.');
    return;
  }

  var TOPIC_LABELS = {
    driving: 'Driving',
    cities: 'Cities',
    scenes: 'Scenes & sims',
    flight: 'Flight',
    water: 'Water',
    shooters: 'Shooters',
    sports: 'Sports'
  };

  var MODEL_LABELS = {
    'GPT-6.3 Astra': 'GPT-6.3 Astra',
    'GPT-6.2 Astra': 'GPT-6.2 Astra',
    'GPT-Ada': 'GPT-Ada',
    'Claude Fable 5.2': 'Claude Fable 5.2',
    'Claude Opus 5.6': 'Claude Opus 5.6',
    'Gemini 4 Neon': 'Gemini 4 Neon',
    'Gemini Neon': 'Gemini Neon',
    'Gemini 4 Carbon': 'Gemini 4 Carbon',
    'Gemini 4 Argon': 'Gemini 4 Argon',
    'MiniMax M4': 'MiniMax M4',
    'GLM-5.4': 'GLM-5.4',
    'Kimi K3.1': 'Kimi K3.1',
    'StepFun Step 5': 'StepFun Step 5',
    'Mixed': 'Mixed models'
  };

  function modelClass(name) {
    var n = String(name || '');
    if (n.indexOf('GPT-Ada') === 0) return 'gptada';
    if (n.indexOf('GPT') === 0) return 'gpt';
    if (n.indexOf('Claude') === 0) return 'claude';
    if (n.indexOf('Gemini') === 0) return 'gemini';
    if (n.indexOf('MiniMax') === 0) return 'minimax';
    if (n.indexOf('GLM') === 0) return 'glm';
    if (n.indexOf('Kimi') === 0) return 'kimi';
    if (n.indexOf('StepFun') === 0) return 'stepfun';
    if (n === 'Mixed') return 'mixed';
    return 'other';
  }

  function modelBadge(family, fullCredit) {
    var label = MODEL_LABELS[family] || family;
    return '<span class="model-badge" data-model="' + modelClass(family) + '" title="' +
      esc(fullCredit || family) + '"><i aria-hidden="true"></i>' + esc(label) + '</span>';
  }

  function provShort(kind) {
    return {
      capture: 'Live capture',
      social: 'Site image',
      gallery: 'Gallery frame',
      listing: 'Listing thumb',
      post: 'X post still',
      official: 'OpenAI image'
    }[kind] || 'Preview';
  }

  function provChip(preview) {
    if (!preview) return '';
    return '<span class="prov" title="' + esc(preview.label) + '">' + esc(provShort(preview.kind)) + '</span>';
  }

  function gateInfo(game) {
    if (game.auth === 'claude') {
      return {
        cls: 'gate--signin', ico: 'lock', label: 'Claude sign-in',
        title: 'Claude artifact. You need a Claude account, and the build opens inside Claude in a real browser.'
      };
    }
    if (game.auth === 'google') {
      return {
        cls: 'gate--signin', ico: 'lock', label: 'Google sign-in',
        title: 'Google AI Studio app. It redirects to Google sign-in before the app opens.'
      };
    }
    if (game.needsBrowserHeaders) {
      return {
        cls: 'gate--browser', ico: 'globe', label: 'Needs a full browser',
        title: 'This ChatGPT Sites build can reject bots or in-app webviews. Open it in a regular Chrome, Edge, Firefox or Safari tab.'
      };
    }
    return null;
  }

  function gateChip(gate, extraClass) {
    return '<span class="gate ' + gate.cls + (extraClass ? ' ' + extraClass : '') + '" title="' + esc(gate.title) +
      '">' + icon(gate.ico) + '<span>' + esc(gate.label) + '</span></span>';
  }

  // ------------------------------------------------------------ static stats + method data
  function countPreviewKinds() {
    var counts = { capture: 0, social: 0, gallery: 0, listing: 0, post: 0, official: 0 };
    data.games.concat(data.watch, data.downloads).forEach(function (item) {
      var kind = item.preview && item.preview.kind;
      if (kind && Object.prototype.hasOwnProperty.call(counts, kind)) counts[kind] += 1;
    });
    return counts;
  }

  function fillStaticData() {
    var kinds = countPreviewKinds();
    var totalPreviews = Object.keys(kinds).reduce(function (sum, k) { return sum + kinds[k]; }, 0);
    var stats = Object.assign({}, data.meta.stats, {
      startPicks: data.startPicks.length,
      previews: totalPreviews
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-stat]'), function (el) {
      var key = el.getAttribute('data-stat');
      if (stats[key] != null) el.textContent = stats[key];
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-prev]'), function (el) {
      var key = el.getAttribute('data-prev');
      if (kinds[key] != null) el.textContent = kinds[key];
    });
    if (data.meta.updatedOn) {
      Array.prototype.forEach.call(document.querySelectorAll('time[data-updated]'), function (el) {
        el.textContent = data.meta.updatedOn;
        if (data.meta.updatedOnIso) el.setAttribute('datetime', data.meta.updatedOnIso);
      });
    }

    $('failList').innerHTML = data.failed.map(function (f) {
      return '<li><p class="fail-title">' + esc(f.title) + '</p><p class="fail-url">' + esc(f.url) +
        '</p><div class="fail-meta"><span class="fail-model">' + esc(f.model) + '</span><span class="fail-result">' +
        esc(f.result) + '</span></div></li>';
    }).join('');

    $('galleryGrid').innerHTML = data.galleries.map(function (g) {
      return '<article class="gallery-card"><h4 class="gallery-name"><a href="' + esc(safeUrl(g.url)) +
        '" target="_blank" rel="noopener noreferrer" aria-label="' + esc(g.name) + ', opens in a new tab">' +
        esc(g.name) + '</a></h4><p class="gallery-note">' + esc(g.note) + '</p><span class="gallery-go">Visit ' +
        icon('ext') + '</span></article>';
    }).join('');
  }

  // ------------------------------------------------------------ hero fan (top 3 picks)
  function renderHeroFan() {
    var classes = ['fan-a', 'fan-b', 'fan-c'];
    var html = [1, 2, 3].map(function (rank, i) {
      var pick = data.startPicks.find(function (p) { return Number(p.num) === rank; });
      var game = data.games.find(function (g) { return g.featuredRank === rank; });
      if (!pick || !game) return '';
      return '<a class="fan-card ' + classes[i] + '" href="' + esc(safeUrl(game.url)) +
        '" target="_blank" rel="noopener noreferrer" aria-label="Play ' + esc(game.title) +
        ', pick ' + rank + ', opens in a new tab">' +
        '<div class="fan-media"><img src="' + esc(game.preview.file) + '" alt="Preview of ' + esc(game.title) +
        '" width="800" height="500"' + (i === 0 ? ' fetchpriority="high"' : '') + '><span class="fan-rank">' + rank + '</span></div>' +
        '<div class="fan-cap"><span class="fan-title">' + esc(game.title) + '</span><span class="fan-go">' +
        icon('ext') + '</span></div></a>';
    }).join('');
    $('heroFan').innerHTML = html;
  }

  // ------------------------------------------------------------ standout rail (20 picks)
  function pickCardHTML(pick, game) {
    var gate = gateInfo(game);
    return '<article class="pick-card" data-id="' + esc(game.id) + '">' +
      '<a class="pick-link" href="' + esc(safeUrl(game.url)) + '" target="_blank" rel="noopener noreferrer" aria-label="Play ' +
      esc(game.title) + ', pick ' + esc(pick.num) + ', opens in a new tab">' +
      '<div class="pick-media"><img src="' + esc(game.preview.file) + '" alt="Preview of ' + esc(game.title) +
      '" width="800" height="500" loading="lazy" decoding="async"><span class="rank">' + esc(pick.num) + '</span>' +
      (gate ? gateChip(gate) : '') + provChip(game.preview) + '</div>' +
      '<div class="pick-body"><h3 class="pick-title">' + esc(game.title) + '</h3>' +
      '<p class="pick-why">' + esc(pick.why) + '</p>' +
      '<div class="pick-foot">' + modelBadge(game.modelFamily, game.model) +
      '<span class="pill-btn">Play ' + icon('ext') + '</span></div></div></a></article>';
  }

  function downloadPickHTML(pick) {
    var dl = data.downloads[0];
    var preview = dl && dl.preview;
    if (!preview) return '';
    return '<article class="pick-card pick-card--downloads">' +
      '<a class="pick-link" href="#downloads" aria-label="See the download options for CRITTERZ and Bite Size Town">' +
      '<div class="pick-media"><img src="' + esc(preview.file) + '" alt="Official OpenAI image for CRITTERZ" width="800" height="500" loading="lazy" decoding="async">' +
      '<span class="rank">' + esc(pick.num) + '</span>' + provChip(preview) + '</div>' +
      '<div class="pick-body"><h3 class="pick-title">' + esc(pick.title) + '</h3>' +
      '<p class="pick-why">' + esc(pick.why) + '</p>' +
      '<div class="pick-foot">' + modelBadge('GPT-Ada', 'GPT-Ada') +
      '<span class="pill-btn">See downloads ' + icon('arrow-down') + '</span></div></div></a></article>';
  }

  function renderPicks() {
    var rail = $('picksRail');
    var picks = data.startPicks.slice().sort(function (a, b) { return Number(a.num) - Number(b.num); });
    rail.innerHTML = picks.map(function (pick) {
      var rank = Number(pick.num);
      if (rank <= 19) {
        var game = data.games.find(function (g) { return g.featuredRank === rank; });
        if (game) return pickCardHTML(pick, game);
      }
      return downloadPickHTML(pick);
    }).join('');

    var prev = $('picksPrev'), next = $('picksNext');
    var ticking = false;
    function step() {
      var card = rail.querySelector('.pick-card');
      if (!card) return 340;
      var styles = window.getComputedStyle(rail);
      var gap = parseFloat(styles.columnGap || styles.gap) || 24;
      return card.getBoundingClientRect().width + gap;
    }
    function updateButtons() {
      var max = rail.scrollWidth - rail.clientWidth;
      prev.disabled = rail.scrollLeft <= 2;
      next.disabled = rail.scrollLeft >= max - 2 || max <= 2;
    }
    prev.addEventListener('click', function () {
      rail.scrollBy({ left: -step(), behavior: prefersReduced() ? 'auto' : 'smooth' });
    });
    next.addEventListener('click', function () {
      rail.scrollBy({ left: step(), behavior: prefersReduced() ? 'auto' : 'smooth' });
    });
    rail.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () { ticking = false; updateButtons(); });
    }, { passive: true });
    window.addEventListener('resize', updateButtons);
    window.requestAnimationFrame(updateButtons);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(updateButtons);
  }

  // ------------------------------------------------------------ watch-only
  function watchKindLabel(kind) {
    var text = String(kind || '');
    if (/film/i.test(text)) return 'Open-source film';
    var duration = text.match(/~?\d+\s*s/);
    if (/X post/i.test(text)) return 'X video' + (duration ? ', ' + duration[0] : '');
    if (/demo/i.test(text)) return 'Video demo';
    return 'Video';
  }

  function renderWatch() {
    $('watchGrid').innerHTML = data.watch.map(function (w) {
      var isX = /^https?:\/\/(www\.|mobile\.)?(x\.com|twitter\.com)\//i.test(w.url);
      var cta = isX ? 'Watch on X' : 'View the film';
      return '<article class="watch-card" data-id="' + esc(w.id) + '">' +
        '<div class="watch-media"><img src="' + esc(w.preview.file) + '" alt="Preview still from ' + esc(w.title) +
        '" width="800" height="500" loading="lazy" decoding="async"><span class="watch-play">' + icon('play') + '</span>' +
        provChip(w.preview) + '</div>' +
        '<div class="watch-body"><h3 class="watch-title"><a href="' + esc(safeUrl(w.url)) +
        '" target="_blank" rel="noopener noreferrer" aria-label="' + (isX ? 'Watch ' : 'Open ') + esc(w.title) +
        ', opens in a new tab">' + esc(w.title) + '</a></h3>' +
        '<p class="watch-desc">' + esc(w.desc) + '</p>' +
        '<span class="watch-kind" title="' + esc(w.kind) + '">' + esc(watchKindLabel(w.kind)) + '</span>' +
        '<div class="watch-foot"><span class="creator' + (w.creator ? '' : ' creator--empty') + '">' +
        esc(w.creator || 'Creator not listed') + '</span><div class="watch-right">' +
        (w.likes != null ? '<span class="likes" title="Likes recorded at scrape time">' + icon('heart') + fmtLikes(w.likes) + '</span>' : '') +
        '<span class="watch-cta">' + esc(cta) + ' ' + icon('ext') + '</span></div></div></div></article>';
    }).join('');
  }

  // ------------------------------------------------------------ downloads
  function renderDownloads() {
    $('downloadsGrid').innerHTML = data.downloads.map(function (d) {
      var links = d.links.map(function (l) {
        return '<a class="btn btn--ink dl-btn" href="' + esc(safeUrl(l.url)) + '" target="_blank" rel="noopener noreferrer" aria-label="Download ' +
          esc(d.title) + ' for ' + esc(l.label) + ', ' + esc(l.size) + ' zip, opens in a new tab">' +
          icon('download') + esc(l.label) + ' <span class="dl-size">' + esc(l.size) + '</span></a>';
      }).join('');
      return '<article class="dl-card" data-id="' + esc(d.id) + '">' +
        '<div class="dl-media"><img src="' + esc(d.preview.file) + '" alt="Official OpenAI image for ' + esc(d.title) +
        '" width="800" height="500" loading="lazy" decoding="async">' + provChip(d.preview) + '</div>' +
        '<div class="dl-body"><div class="dl-meta">' + modelBadge('GPT-Ada', 'GPT-Ada') +
        '<span class="tag tag--engine">' + esc(d.engine || 'Unreal Engine') + '</span></div>' +
        '<h3 class="dl-title">' + esc(d.title) + '</h3><p class="dl-desc">' + esc(d.desc) + '</p>' +
        '<div class="dl-actions">' + links + '</div>' +
        (d.announcement ? '<a class="text-link" href="' + esc(safeUrl(d.announcement)) +
          '" target="_blank" rel="noopener noreferrer">Read OpenAI\'s announcement ' + icon('ext') + '</a>' : '') +
        '</div></article>';
    }).join('');
  }

  // ------------------------------------------------------------ world browser
  var state = { q: '', topic: 'all', model: 'all', access: 'all', style: 'all', sort: 'curated', page: 1 };

  function readStateFromUrl() {
    var params;
    try { params = new URLSearchParams(window.location.search); } catch (e) { return; }
    var q = params.get('q');
    if (q) state.q = q.slice(0, 80);
    var topic = params.get('topic');
    if (topic && Object.prototype.hasOwnProperty.call(TOPIC_LABELS, topic)) state.topic = topic;
    var model = params.get('model');
    if (model && data.meta.modelCounts.some(function (m) { return m.name === model; })) state.model = model;
    var access = params.get('access');
    if (access === 'direct' || access === 'headers' || access === 'signin') state.access = access;
    if (params.get('style') === 'realistic') state.style = 'realistic';
    var sort = params.get('sort');
    if (sort === 'likes' || sort === 'az' || sort === 'curated') state.sort = sort;
  }

  function syncUrl() {
    if (!/^https?:$/.test(window.location.protocol)) return;
    try {
      var url = new URL(window.location.href);
      var map = { q: state.q, topic: state.topic, model: state.model, access: state.access, style: state.style, sort: state.sort };
      Object.keys(map).forEach(function (key) {
        var value = map[key];
        var isDefault = (key === 'sort' && value === 'curated') || (key !== 'sort' && value === 'all') || value === '';
        if (isDefault) url.searchParams.delete(key);
        else url.searchParams.set(key, value);
      });
      window.history.replaceState(null, '', url.toString());
    } catch (e) { /* URL syncing is a convenience; filtering still works without it. */ }
  }

  function accessKind(game) {
    if (game.auth) return 'signin';
    if (game.needsBrowserHeaders) return 'headers';
    return 'direct';
  }

  var games = data.games.map(function (game, index) {
    var item = Object.assign({}, game);
    item._idx = index;
    item._access = accessKind(game);
    item._hay = normalize([
      game.title, game.desc, game.creator || '', game.model, (game.models || []).join(' '),
      TOPIC_LABELS[game.topic] || '', (data.meta.chapters[game.chapter] || {}).label || '',
      game.stylised ? 'stylised' : 'realistic', game.auth ? game.auth + ' sign-in login' : '',
      game.needsBrowserHeaders ? 'browser headers chatgpt.site' : '', game.id
    ].join(' '));
    return item;
  });

  var TOPICS = ['driving', 'cities', 'scenes', 'flight', 'water', 'shooters', 'sports'];
  var topicCounts = {};
  var accessCounts = { direct: 0, headers: 0, signin: 0 };
  games.forEach(function (g) {
    topicCounts[g.topic] = (topicCounts[g.topic] || 0) + 1;
    accessCounts[g._access] += 1;
  });

  function buildControls() {
    $('topicChips').innerHTML = '<button class="chip" type="button" data-topic="all">All <span class="count">' +
      games.length + '</span></button>' + TOPICS.map(function (t) {
        return '<button class="chip" type="button" data-topic="' + t + '">' + esc(TOPIC_LABELS[t]) +
          ' <span class="count">' + (topicCounts[t] || 0) + '</span></button>';
      }).join('');

    $('modelSelect').innerHTML = '<option value="all">All models</option>' + data.meta.modelCounts.map(function (m) {
      return '<option value="' + esc(m.name) + '">' + esc(MODEL_LABELS[m.name] || m.name) + ' (' + m.count + ')</option>';
    }).join('');

    $('accessSelect').innerHTML =
      '<option value="all">Any access</option>' +
      '<option value="direct">Opens directly (' + accessCounts.direct + ')</option>' +
      '<option value="headers">Needs a full browser (' + accessCounts.headers + ')</option>' +
      '<option value="signin">Sign-in required (' + accessCounts.signin + ')</option>';

    $('searchInput').value = state.q;
    $('modelSelect').value = state.model;
    $('accessSelect').value = state.access;
    $('sortSelect').value = state.sort;
    $('realisticToggle').setAttribute('aria-pressed', state.style === 'realistic' ? 'true' : 'false');
    syncPressed();
  }

  function syncPressed() {
    Array.prototype.forEach.call(document.querySelectorAll('#topicChips .chip'), function (chip) {
      chip.setAttribute('aria-pressed', chip.getAttribute('data-topic') === state.topic ? 'true' : 'false');
    });
  }

  function hasActiveFilters() {
    return !!(state.q || state.topic !== 'all' || state.model !== 'all' || state.access !== 'all' || state.style !== 'all');
  }

  function filteredGames() {
    var tokens = normalize(state.q).split(/\s+/).filter(Boolean);
    var list = games.filter(function (g) {
      if (state.topic !== 'all' && g.topic !== state.topic) return false;
      if (state.model !== 'all' && g.modelFamily !== state.model) return false;
      if (state.access !== 'all' && g._access !== state.access) return false;
      if (state.style === 'realistic' && g.stylised) return false;
      for (var i = 0; i < tokens.length; i += 1) {
        if (g._hay.indexOf(tokens[i]) === -1) return false;
      }
      return true;
    });
    list.sort(function (a, b) {
      if (state.sort === 'likes') {
        var diff = (b.likes == null ? -1 : b.likes) - (a.likes == null ? -1 : a.likes);
        if (diff !== 0) return diff;
      } else if (state.sort === 'az') {
        var az = a.title.localeCompare(b.title, 'en', { sensitivity: 'base' });
        if (az !== 0) return az;
      }
      var af = a.featuredRank == null ? 999 : a.featuredRank;
      var bf = b.featuredRank == null ? 999 : b.featuredRank;
      if (af !== bf) return af - bf;
      return a._idx - b._idx;
    });
    return list;
  }

  function cardHTML(g) {
    var gate = gateInfo(g);
    return '<article class="card" data-id="' + esc(g.id) + '">' +
      '<div class="card-media"><img src="' + esc(g.preview.file) + '" alt="Preview of ' + esc(g.title) +
      '" width="800" height="500" loading="lazy" decoding="async">' + (gate ? gateChip(gate) : '') + provChip(g.preview) + '</div>' +
      '<div class="card-body"><div class="card-meta">' + modelBadge(g.modelFamily, g.model) +
      (g.stylised ? '<span class="tag tag--stylised">Stylised</span>' : '') +
      (g.likes != null ? '<span class="likes" title="Likes recorded when the galleries were scraped">' + icon('heart') + fmtLikes(g.likes) + '</span>' : '') +
      '</div><h3 class="card-title"><a href="' + esc(safeUrl(g.url)) + '" target="_blank" rel="noopener noreferrer" aria-label="Play ' +
      esc(g.title) + ', opens in a new tab">' + esc(g.title) + '</a></h3>' +
      '<p class="card-desc">' + esc(g.desc) + '</p>' +
      '<div class="card-foot"><span class="creator' + (g.creator ? '' : ' creator--empty') + '" title="' +
      esc(g.creator || 'No creator recorded in the source gallery') + '">' + esc(g.creator || 'Creator not listed') + '</span>' +
      '<span class="card-cta" aria-hidden="true">Play ' + icon('ext') + '</span></div></div></article>';
  }

  function renderGrid() {
    var grid = $('worldsGrid');
    var empty = $('emptyState');
    var list = filteredGames();
    var total = list.length;
    var pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    if (state.page > pages) state.page = pages;
    var shown = Math.min(total, state.page * PAGE_SIZE);
    var active = hasActiveFilters();

    grid.innerHTML = list.slice(0, shown).map(cardHTML).join('');
    grid.hidden = total === 0;
    grid.setAttribute('aria-busy', 'false');
    empty.hidden = total !== 0;

    var count = $('resultCount');
    if (total === 0) {
      count.textContent = 'No worlds match those filters';
    } else {
      count.innerHTML = 'Showing <strong>' + shown + '</strong> of <strong>' + total + '</strong> ' +
        (active ? (total === 1 ? 'matching world' : 'matching worlds') : (total === 1 ? 'world' : 'worlds'));
    }

    $('clearFilters').hidden = !active;
    $('searchClear').hidden = !state.q;
    $('realisticToggle').setAttribute('aria-pressed', state.style === 'realistic' ? 'true' : 'false');

    var loadWrap = $('loadMoreWrap'), loadBtn = $('loadMore'), loadNote = $('loadNote');
    loadWrap.hidden = total === 0;
    if (total > 0) {
      if (shown < total) {
        loadBtn.hidden = false;
        loadBtn.textContent = 'Show ' + Math.min(PAGE_SIZE, total - shown) + ' more ' + (total - shown === 1 ? 'world' : 'worlds');
        loadNote.textContent = shown + ' of ' + total + ' shown';
      } else {
        loadBtn.hidden = true;
        loadNote.textContent = 'All ' + total + ' ' + (total === 1 ? 'world' : 'worlds') + ' shown';
      }
    }

    if (total === 0) {
      $('emptyTitle').textContent = state.q ? 'No worlds match “' + state.q.trim() + '”.' : 'No worlds match those filters.';
    }
  }

  function refresh() {
    state.page = 1;
    renderGrid();
    syncUrl();
  }

  function clearAllFilters(focusSearch) {
    state.q = '';
    state.topic = 'all';
    state.model = 'all';
    state.access = 'all';
    state.style = 'all';
    $('searchInput').value = '';
    $('modelSelect').value = 'all';
    $('accessSelect').value = 'all';
    syncPressed();
    state.page = 1;
    renderGrid();
    syncUrl();
    if (focusSearch) $('searchInput').focus();
  }

  function wireControls() {
    var search = $('searchInput');
    search.addEventListener('input', function () {
      state.q = search.value;
      refresh();
    });
    $('searchClear').addEventListener('click', function () {
      search.value = '';
      state.q = '';
      refresh();
      search.focus();
    });
    $('topicChips').addEventListener('click', function (event) {
      var chip = event.target.closest('button[data-topic]');
      if (!chip) return;
      state.topic = chip.getAttribute('data-topic');
      syncPressed();
      refresh();
    });
    $('realisticToggle').addEventListener('click', function () {
      state.style = state.style === 'realistic' ? 'all' : 'realistic';
      refresh();
    });
    $('modelSelect').addEventListener('change', function (event) {
      state.model = event.target.value;
      refresh();
    });
    $('accessSelect').addEventListener('change', function (event) {
      state.access = event.target.value;
      refresh();
    });
    $('sortSelect').addEventListener('change', function (event) {
      state.sort = event.target.value;
      refresh();
    });
    $('clearFilters').addEventListener('click', function () { clearAllFilters(true); });
    $('emptyClear').addEventListener('click', function () { clearAllFilters(true); });
    $('loadMore').addEventListener('click', function () {
      state.page += 1;
      renderGrid();
    });
  }

  // ------------------------------------------------------------ random world
  function wireRandom() {
    var pool = games.filter(function (g) { return g._access === 'direct' && !g.stylised; });
    var lastId = null;
    $('randomBtn').addEventListener('click', function () {
      var options = pool.length > 1 ? pool.filter(function (g) { return g.id !== lastId; }) : pool;
      if (!options.length) return;
      var pick = options[Math.floor(Math.random() * options.length)];
      lastId = pick.id;
      var link = document.createElement('a');
      link.href = pick.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      document.body.appendChild(link);
      link.click();
      link.remove();
      showToast('Opened ' + pick.title + ' in a new tab');
    });
  }

  // ------------------------------------------------------------ support dialog
  function legacyCopy(text) {
    var area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.top = '-1000px';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (error) { ok = false; }
    area.remove();
    return ok;
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).catch(function () {
        if (!legacyCopy(text)) throw new Error('Copy failed');
      });
    }
    return legacyCopy(text) ? Promise.resolve() : Promise.reject(new Error('Copy failed'));
  }

  function wireSupport() {
    var dialog = $('supportDialog');
    if (!dialog) return;
    var closeBtn = $('supportClose');
    var copyBtn = $('copyUpi');
    var copyLabel = copyBtn ? copyBtn.querySelector('span') : null;
    var copyReset = null;
    var returnFocus = null;

    function setCopyLabel(text) {
      if (copyLabel) copyLabel.textContent = text;
    }
    function closeDialog() {
      if (typeof dialog.close === 'function') {
        if (dialog.open) dialog.close();
        document.documentElement.classList.remove('dialog-open');
        return;
      }
      dialog.removeAttribute('open');
      document.documentElement.classList.remove('dialog-open');
      if (returnFocus && returnFocus.focus) returnFocus.focus();
    }
    function openDialog(trigger) {
      returnFocus = trigger || document.activeElement;
      if (typeof dialog.showModal === 'function') {
        if (!dialog.open) dialog.showModal();
      } else {
        dialog.setAttribute('open', '');
        if (closeBtn) closeBtn.focus();
      }
      document.documentElement.classList.add('dialog-open');
    }

    Array.prototype.forEach.call(document.querySelectorAll('[data-open-support]'), function (trigger) {
      trigger.addEventListener('click', function () { openDialog(trigger); });
    });
    if (closeBtn) closeBtn.addEventListener('click', closeDialog);
    dialog.addEventListener('close', function () {
      document.documentElement.classList.remove('dialog-open');
      if (copyReset) window.clearTimeout(copyReset);
      setCopyLabel('Copy UPI ID');
    });
    dialog.addEventListener('cancel', function () {
      document.documentElement.classList.remove('dialog-open');
      if (typeof dialog.close !== 'function') closeDialog();
    });
    dialog.addEventListener('click', function (event) {
      if (event.target !== dialog) return;
      var rect = dialog.getBoundingClientRect();
      var inside = event.clientX >= rect.left && event.clientX <= rect.right &&
        event.clientY >= rect.top && event.clientY <= rect.bottom;
      if (!inside) closeDialog();
    });
    if (copyBtn) {
      copyBtn.addEventListener('click', function () {
        var upi = copyBtn.getAttribute('data-upi') || '';
        if (!upi) return;
        copyText(upi).then(function () {
          setCopyLabel('Copied');
          showToast('UPI ID copied');
          if (copyReset) window.clearTimeout(copyReset);
          copyReset = window.setTimeout(function () { setCopyLabel('Copy UPI ID'); }, 2200);
        }).catch(function () {
          setCopyLabel('Copy failed');
          showToast('Could not copy — select the UPI ID above');
        });
      });
    }
  }

  // ------------------------------------------------------------ visitor count
  var VISITOR_API = 'https://abacus.jasoncameron.dev';
  // Legacy namespace kept after the GitHub Pages move so the visitor total carries over.
  var VISITOR_NAMESPACE = 'prompted-worlds.netlify.app';
  var VISITOR_KEY = 'visitors';
  var VISITOR_STORAGE_KEY = 'prompted_visitor_counted_v1';
  var VISITOR_TIMEOUT_MS = 5000;

  function visitorSiteAllowed() {
    if (!/^https?:$/.test(window.location.protocol)) return false;
    var host = String(window.location.hostname || '').toLowerCase();
    if (!host || host === 'localhost' || host === '0.0.0.0' || host === '::1' || host === '[::1]') return false;
    if (/^127\./.test(host) || /\.local$/.test(host)) return false;
    return true;
  }

  function visitorValue(payload) {
    if (!payload || payload.value == null) return null;
    var value = Number(payload.value);
    return Number.isFinite(value) && value >= 0 ? Math.floor(value) : null;
  }

  function visitorUrl(action) {
    return VISITOR_API + '/' + action + '/' + VISITOR_NAMESPACE + '/' + VISITOR_KEY;
  }

  function fetchVisitor(url) {
    var controller = typeof AbortController === 'function' ? new AbortController() : null;
    var timer = controller ? window.setTimeout(function () { controller.abort(); }, VISITOR_TIMEOUT_MS) : null;
    function stopTimer() {
      if (timer) { window.clearTimeout(timer); timer = null; }
    }
    return window.fetch(url, {
      method: 'GET',
      mode: 'cors',
      credentials: 'omit',
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
      headers: { Accept: 'application/json' },
      signal: controller ? controller.signal : undefined
    }).then(function (response) {
      stopTimer();
      return response.json().catch(function () { return null; }).then(function (payload) {
        return { ok: response.ok, status: response.status, payload: payload };
      });
    }, function (error) {
      stopTimer();
      throw error;
    });
  }

  function loadVisitorCount() {
    try {
      if (!visitorSiteAllowed() || typeof window.fetch !== 'function') return;
      var counted = false;
      try { counted = window.localStorage.getItem(VISITOR_STORAGE_KEY) === '1'; } catch (error) { counted = false; }
      fetchVisitor(visitorUrl(counted ? 'get' : 'hit')).then(function (result) {
        if (counted && result.status === 404) return fetchVisitor(visitorUrl('hit'));
        return result;
      }).then(function (result) {
        if (!result || !result.ok) return;
        var value = visitorValue(result.payload);
        if (value == null) return;
        try { window.localStorage.setItem(VISITOR_STORAGE_KEY, '1'); } catch (error) { /* display still works */ }
        var badge = $('visitorBadge'), count = $('visitorCount');
        if (!badge || !count) return;
        var label = value.toLocaleString('en-US') + (value === 1 ? ' visitor' : ' visitors');
        count.textContent = label;
        badge.setAttribute('aria-label', 'Approximate visitor count: ' + label + ', counted once per browser');
        badge.hidden = false;
      }).catch(function () { /* Visitor count is decorative; stay hidden if the API fails. */ });
    } catch (error) { /* Never let the optional count interfere with the catalogue. */ }
  }

  // ------------------------------------------------------------ boot
  try {
    readStateFromUrl();
    fillStaticData();
    renderHeroFan();
    renderPicks();
    buildControls();
    wireControls();
    renderGrid();
    renderWatch();
    renderDownloads();
    wireRandom();
    wireSupport();
    loadVisitorCount();
  } catch (error) {
    fatal(error);
  }
})();
