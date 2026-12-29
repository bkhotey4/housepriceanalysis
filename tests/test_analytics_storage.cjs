// Run with node --test tests/test_analytics_storage.cjs.
// The real loader and settings/menu functions run against shared synthetic storage;
// script appends are observed without any network or real analytics token.
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const web = process.env.ANALYTICS_WEB || resolve(__dirname, '../web');
const main = readFileSync(resolve(web, 'js/main.js'), 'utf8');
const loader = readFileSync(resolve(web, 'js/analytics.js'), 'utf8');
const KEY = 'housepriceanalysis.analytics';
const TOKEN = '0123456789abcdef'.repeat(2);
function slice(a, b) {
  const i = main.indexOf(a), j = main.indexOf(b, i);
  assert.ok(i >= 0 && j > i, a);
  return main.slice(i, j);
}
const code = [
  slice('const STORE = ', '\nfunction ramp'),
  slice('function loadStore()', '\n// ------------------------------------------------------------------ 資料').replace('export function', 'function'),
  slice('function renderMenu()', '\nfunction budgetCalc'),
  slice('function onSetting(el)', '\n// 外觀：'),
].join('\n');

function storage(seed = {}) {
  const data = new Map(Object.entries(seed));
  return {
    denyRead: false, denyWrite: false,
    getItem(k) { if (this.denyRead) throw Error('denied'); return data.get(k) ?? null; },
    setItem(k, v) { if (this.denyWrite) throw Error('denied'); data.set(k, String(v)); },
  };
}
function mapTab(localStorage, origin = 'https://housepricetw.pages.dev') {
  const notices = [], events = {};
  const menu = {innerHTML:''};
  const common = {addEventListener() {}, classList: {remove() {}}};
  const ctx = {
    localStorage, S: {settings:{}, watch:[]}, location:{origin},
    window:{addEventListener:(name, fn) => events[name] = fn},
    document: {querySelector: () => ({dataset: {site: TOKEN}})},
    $: sel => sel === '#menu-body' ? menu : common,
    D: {tw:false, meta:{}}, L: {fmtNum:String, PUBLIC_HOME:'https://housepricetw.pages.dev/'}, FLOOD_URL:'test',
    esc:String, isStandalone: () => true, budgetCalc: () => '', workplaceOptions: () => '',
    modeName: () => '', problemSection: () => '', toast: m => notices.push(m),
    view: {show:{}, request() {}},
  };
  vm.createContext(ctx);
  vm.runInContext(code + '\nloadStore();', ctx);
  return {
    ctx, notices, storageEvent: e => events.storage(e),
    toggle(key, checked) {
      const el = {dataset:{set:key}, type:'checkbox', checked};
      ctx.onSetting(el);
      return el.checked;
    },
    analyticsChecked() {
      ctx.renderMenu();
      return /data-set="analytics" checked/.test(menu.innerHTML);
    },
  };
}
function page(storage, {path='/housepriceanalysis/', origin='https://bkhotey4.github.io', host='bkhotey4.github.io', token=TOKEN, nav={}, duplicate=false, redirecting=false} = {}) {
  const appends = [];
  vm.runInNewContext(loader, {
    document: {
      currentScript:{dataset:{site:token,host}}, documentElement:{dataset:redirecting ? {redirecting:'true'} : {}},
      querySelector: () => duplicate ? {} : null,
      createElement: () => ({dataset:{}}),
      head:{append: s => appends.push(s)},
    },
    location: {origin, pathname:path},
    navigator: {onLine:true, ...nav}, localStorage:storage,
  });
  return appends;
}
const offLegacy = JSON.stringify({settings:{analytics:false, town:true}, watch:[]});
test('two maps opened before opt-out: unrelated layer change cannot re-enable map or trend', () => {
  const st = storage(), a = mapTab(st), b = mapTab(st);
  assert.equal(page(st).length, 1);
  a.toggle('analytics', false);
  b.toggle('town', false);
  for (const path of ['/housepriceanalysis/', '/housepriceanalysis/index.html','/housepriceanalysis/trend.html']) {
    assert.equal(page(st,{path}).length, 0);
  }
  assert.equal(b.analyticsChecked(), false);
  assert.equal(mapTab(st).analyticsChecked(), false);
  assert.equal(JSON.parse(st.getItem('dth_v1')).settings.town, false);
});
test('explicit re-enable overrides stored legacy false and survives stale layer saving', () => {
  const st = storage({dth_v1:offLegacy});
  const a = mapTab(st), b = mapTab(st);
  assert.equal(a.analyticsChecked(), false);
  a.toggle('analytics', true);
  b.toggle('town', false);
  assert.equal(b.analyticsChecked(), true);
  assert.equal(page(st).length, 1);
  assert.equal(page(st,{path:'/housepriceanalysis/trend.html'}).length, 1);
  assert.equal(JSON.parse(st.getItem('dth_v1')).settings.analytics, false);
});
test('old storage with legacy false is still respected', () => {
  const st = storage({dth_v1:offLegacy});
  assert.equal(st.getItem(KEY), null);
  assert.equal(mapTab(st).analyticsChecked(), false);
  assert.equal(page(st).length, 0);
});
test('explicit off takes precedence over legacy true', () => {
  const st = storage({dth_v1:JSON.stringify({settings:{analytics:true}}), [KEY]:'off'});
  assert.equal(mapTab(st).analyticsChecked(), false);
  assert.equal(page(st).length, 0);
});
test('explicit writes do not rewrite settings/watch or an unrelated key', () => {
  const state = JSON.stringify({settings:{town:true}, watch:[{id:'synthetic'}]});
  const st = storage({dth_v1:state, other:'unrelated'});
  const a = mapTab(st);
  a.toggle('analytics', false);
  assert.equal(st.getItem(KEY),'off');
  assert.equal(st.getItem('dth_v1'),state);
  assert.equal(st.getItem('other'),'unrelated');
});
test('failed enable and disable revert checkbox to persisted value and warn', () => {
  for (const prior of ['off','on']) {
    const st = storage({[KEY]:prior});
    const tab = mapTab(st);
    st.denyWrite = true;
    assert.equal(tab.toggle('analytics', prior === 'off'), prior === 'on');
    assert.equal(st.getItem(KEY), prior);
    assert.equal(tab.notices.length,1);
    assert.match(tab.notices[0], /無法儲存流量統計設定/);
  }
});
test('denied storage and malformed JSON fail closed in loader and menu', () => {
  const st = storage({dth_v1:'bad json'});
  assert.equal(page(st).length, 0);
  assert.equal(mapTab(st).analyticsChecked(), false);
  st.denyRead = true;
  assert.equal(page(st).length, 0);
  assert.equal(mapTab(st).analyticsChecked(), false);
});
test('unexpected dedicated value fails closed', () => {
  const st = storage({[KEY]:'unexpected'});
  assert.equal(page(st).length, 0);
  assert.equal(mapTab(st).analyticsChecked(), false);
});
test('explicit on cannot override DNT, GPC, automation, offline or preview exclusions', () => {
  const st = storage({[KEY]:'on'});
  for (const opts of [
    {nav:{doNotTrack:'1'}}, {nav:{globalPrivacyControl:true}}, {nav:{webdriver:true}},
    {nav:{onLine:false}}, {origin:'https://localhost'}, {origin:'http://bkhotey4.github.io'},
    {path:'/other/'}, {token:'invalid'}, {duplicate:true},
  ]) assert.equal(page(st,opts).length, 0);
});
test('ordinary page loads one script with existing payload and referrer policy', () => {
  const st = storage({[KEY]:'on'});
  const scripts = page(st);
  assert.equal(scripts.length,1);
  assert.equal(scripts[0].src,'https://static.cloudflareinsights.com/beacon.min.js');
  assert.equal(scripts[0].referrerPolicy,'strict-origin');
  assert.deepEqual(JSON.parse(scripts[0].dataset.cfBeacon),{token:TOKEN,spa:false});
});

const NEW_HOST = 'housepricetw.pages.dev';
const atlas = (path='/', extra={}) => ({origin:'https://' + NEW_HOST, host:NEW_HOST, path, ...extra});
test('new Cloudflare marker allows home and both trend routes, not unrelated paths', () => {
  const st = storage();
  for (const path of ['/', '/index.html', '/trend', '/trend.html']) {
    assert.equal(page(st, atlas(path)).length, 1);
  }
  for (const opts of [
    atlas('/other'), atlas('/housepriceanalysis/'), atlas('/',{host:'bkhotey4.github.io'}),
    atlas('/',{origin:'https://tw-homeatlas.pages.dev'}), atlas('/',{host:''}),
    atlas('/',{origin:'http://' + NEW_HOST}),
  ]) assert.equal(page(st, opts).length, 0);
  assert.equal(page(st, {path:'/housepriceanalysis/trend'}).length, 0);
});

test('new site also protects a same-origin opt-out from stale settings; old site is separate', () => {
  const newStorage = storage(), oldStorage = storage();
  const a = mapTab(newStorage), b = mapTab(newStorage);
  a.toggle('analytics', false);
  b.toggle('town', false);
  for (const path of ['/', '/trend', '/trend.html']) {
    assert.equal(page(newStorage, atlas(path)).length, 0);
  }
  assert.equal(b.analyticsChecked(), false);
  assert.equal(page(oldStorage).length, 1);
  assert.equal(oldStorage.getItem(KEY), null);
  b.toggle('analytics', true);
  assert.equal(page(newStorage, atlas('/trend')).length, 1);
  assert.equal(page(newStorage, atlas('/trend', {nav:{globalPrivacyControl:true}})).length, 0);
  assert.equal(page(newStorage, atlas('/', {nav:{doNotTrack:'1'}})).length, 0);
});

test('redirected old page never starts a beacon even with explicit on', () => {
  assert.equal(page(storage({[KEY]:'on'}), {redirecting:true}).length, 0);
});

test('watchlist merge and cross-tab listener preserve separate analytics preference', () => {
  const original = {settings:{town:true}, watch:[{id:'same', name:'current'}]};
  const st = storage({dth_v1:JSON.stringify(original)});
  const map = mapTab(st);
  map.toggle('analytics', false);
  const before = st.getItem('dth_v1');
  const transfer = readFileSync(resolve(web, 'js/transfer.js'), 'utf8');
  const end = transfer.indexOf('// 僅在新站獨立的接收頁');
  assert.ok(end > 0);
  const receiver = vm.createContext({localStorage:st});
  vm.runInContext(transfer.slice(0, end), receiver);
  const incoming = [{id:'same',name:'old'}, {id:'new', name:'added', analytics:true}];
  assert.equal(receiver.merge(incoming), 1);
  const after = st.getItem('dth_v1');
  map.storageEvent({key:'dth_v1',oldValue:before,newValue:after});
  map.storageEvent({key:KEY,oldValue:'on',newValue:'off'});
  map.toggle('town', false);
  const saved = JSON.parse(st.getItem('dth_v1'));
  assert.deepEqual(saved.watch.map(w => [w.id,w.name]), [['same','current'],['new','added']]);
  assert.equal('analytics' in saved.watch[1], false);
  assert.equal(saved.settings.town,false);
  assert.equal(st.getItem(KEY),'off');
  assert.equal(map.analyticsChecked(),false);
  assert.equal(page(st, atlas('/trend')).length,0);
});
