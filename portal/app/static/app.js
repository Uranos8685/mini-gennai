// ミニ源内の画面。フォームの作り方と送る値の変換は、源内Web（genai-web）の
// transformFormData.ts / processFormFiles.ts / buildPayload.ts に合わせています。
'use strict';

const view = document.getElementById('view');
const PENDING = ['ACCEPTED', 'PENDING', 'IN_PROGRESS', 'RUNNING'];
let pollTimer = null;

// ---------- 小さな道具 ----------

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (v === true) el.setAttribute(k, '');
    else el.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function md(text) {
  const div = h('div', { class: 'md' });
  const src = String(text ?? '');
  if (window.marked && window.DOMPurify) div.innerHTML = DOMPurify.sanitize(marked.parse(src));
  else div.textContent = src; // CDN が読めないときは文字のまま
  return div;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    body: opts.body && typeof opts.body !== 'string' ? JSON.stringify(opts.body) : opts.body,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail ?? data));
  return data;
}

function sizeToBytes(s) {
  const m = /^\s*([\d.]+)\s*(KB|MB|GB)\s*$/i.exec(String(s || ''));
  if (!m) return null;
  return Number(m[1]) * { KB: 1024, MB: 1024 ** 2, GB: 1024 ** 3 }[m[2].toUpperCase()];
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1] || '');
    r.onerror = () => reject(new Error('ファイルを読めませんでした。'));
    r.readAsDataURL(file);
  });
}

function fmtDate(sec) { return new Date(sec * 1000).toLocaleString('ja-JP'); }

function shorten(value) { // 表示用に Base64 を短くする
  return JSON.parse(JSON.stringify(value ?? null, (k, v) =>
    (k === 'content' || k === 'contents') && typeof v === 'string' && v.length > 80 ? `${v.slice(0, 40)}…（${v.length}文字）` : v));
}

function render(...nodes) { view.replaceChildren(...nodes.flat().filter(n => n !== null && n !== undefined && n !== false)); }

function fail(err) { return h('div', { class: 'note err' }, err.message || String(err)); }

// ---------- フォームの自動生成 ----------

const HIDDEN_KEYS = ['conversation_history'];

function buildForm(format) {
  const form = h('form', { novalidate: true });
  for (const [key, d] of Object.entries(format)) {
    if (d.type === 'hidden' || HIDDEN_KEYS.includes(key)) continue;
    const title = [d.title || key, d.required ? h('span', { class: 'req' }, '必須') : null];
    const desc = d.desc ? h('span', { class: 'desc' }, d.desc) : null;
    const common = { name: key, required: d.required };
    let control;
    switch (d.type) {
      case 'text':
        control = h('input', { ...common, type: 'text', minlength: d.min_length, maxlength: d.max_length, value: d.default_value });
        break;
      case 'number':
        control = h('input', { ...common, type: 'number', min: d.min, max: d.max, step: 'any', value: d.default_value });
        break;
      case 'textarea': {
        control = h('textarea', { ...common, minlength: d.min_length, maxlength: d.max_length });
        control.value = d.default_value ?? '';
        break;
      }
      case 'file':
        control = h('input', { ...common, type: 'file', accept: d.accept, multiple: d.multiple });
        break;
      case 'select':
        control = h('select', common,
          d.required ? null : h('option', { value: '' }, '（選択しない）'),
          (d.items || []).map(it => h('option', { value: it.value, selected: String(it.value) === String(d.default_value) }, it.title)));
        break;
      case 'checkbox':
      case 'radio':
        form.append(h('fieldset', { 'data-key': key },
          h('legend', {}, ...title), desc,
          (d.items || []).map(it => h('label', {},
            h('input', { type: d.type, name: key, value: it.value, checked: String(it.value) === String(d.default_value) }),
            it.title))));
        continue;
      default:
        continue;
    }
    form.append(h('label', { class: 'field' }, h('span', { class: 't' }, ...title), desc, control));
  }
  return form;
}

// フォームの値を、源内Webと同じ形の inputs にする
async function collectInputs(form, format, systemPromptKey) {
  const data = {};
  const files = [];
  const errors = [];
  for (const [key, d] of Object.entries(format)) {
    if (HIDDEN_KEYS.includes(key)) continue;
    const label = d.title || key;
    if (d.type === 'hidden') { data[key] = d.default_value; continue; }
    if (d.type === 'file') {
      const input = form.querySelector(`input[name="${CSS.escape(key)}"]`);
      const list = Array.from(input?.files || []);
      const maxCount = d.max_file_count ?? (d.multiple ? 100 : 1);
      if (d.required && list.length === 0) errors.push(`「${label}」を選んでください。`);
      if (list.length > maxCount) errors.push(`「${label}」は${maxCount}個までです。`);
      const encoded = [];
      for (const f of list) {
        const content = await fileToBase64(f);
        const limit = sizeToBytes(d.max_size);
        // 仕様どおり、Base64 にした後の大きさで確かめる
        if (limit && content.length > limit) errors.push(`「${f.name}」が大きすぎます（Base64後 ${content.length} バイト、上限 ${d.max_size}）。`);
        encoded.push({ filename: f.name, content });
      }
      if (encoded.length) files.push({ key, files: encoded });
      continue;
    }
    if (d.type === 'checkbox') {
      const vals = Array.from(form.querySelectorAll(`input[name="${CSS.escape(key)}"]:checked`)).map(i => i.value);
      if (d.required && vals.length === 0) errors.push(`「${label}」を1つ以上選んでください。`);
      data[key] = vals.join(',');
      continue;
    }
    if (d.type === 'radio') {
      const v = form.querySelector(`input[name="${CSS.escape(key)}"]:checked`)?.value ?? '';
      if (d.required && !v) errors.push(`「${label}」を選んでください。`);
      data[key] = v;
      continue;
    }
    const el = form.elements.namedItem(key);
    const v = el ? el.value : '';
    if (d.required && String(v).trim() === '') errors.push(`「${label}」を入力してください。`);
    if (v && d.min_length && v.length < d.min_length) errors.push(`「${label}」は${d.min_length}文字以上にしてください。`);
    if (v && d.max_length && v.length > d.max_length) errors.push(`「${label}」は${d.max_length}文字以内にしてください。`);
    if (d.type === 'number' && v !== '') {
      if (d.min !== undefined && Number(v) < d.min) errors.push(`「${label}」は${d.min}以上にしてください。`);
      if (d.max !== undefined && Number(v) > d.max) errors.push(`「${label}」は${d.max}以下にしてください。`);
    }
    data[key] = v;
  }

  // 源内Webの transformFormData と同じ変換：数字の文字列は数値、"true"/"false" は真偽値
  const NUMBER_REGEXP = /^[-]?([1-9]\d*|0)(\.\d+)?$/;
  for (const [k, v] of Object.entries(data)) {
    if (typeof v !== 'string') continue;
    if (NUMBER_REGEXP.test(v)) data[k] = Number(v);
    else if (v === 'true') data[k] = true;
    else if (v === 'false') data[k] = false;
  }

  // システムプロンプトの {{キー}} を他の入力で置き換える（源内Webの buildPayload と同じ）
  if (systemPromptKey && data[systemPromptKey]) {
    data[systemPromptKey] = String(data[systemPromptKey]).replace(/\{\{(\w+)\}\}/g,
      (m, name) => (data[name] !== undefined && data[name] !== null ? String(data[name]) : m));
  }
  return { data, files, errors };
}

// ---------- 画面：AIアプリ一覧 ----------

async function showHome() {
  const apps = await api('/api/apps');
  render(
    h('h1', {}, 'AIアプリ'),
    h('p', { class: 'muted' }, '源内の「行政実務用AIアプリ」の登録と実行を、手元で試すための画面です。'),
    apps.length === 0
      ? h('div', { class: 'card' }, 'まだ登録がありません。', h('a', { href: '#/apps/new' }, 'AIアプリを登録'), 'から、サンプルを読み込んで試せます。')
      : h('div', { class: 'grid' }, apps.map(a => h('div', { class: 'card' },
          h('a', { class: 'title', href: `#/apps/${a.id}` }, a.name),
          h('span', { class: 'muted' }, a.description || '（概要なし）'),
          a.warnings.length ? h('span', { class: 'badge' }, `源内との違い ${a.warnings.length}件`) : null))),
  );
}

// ---------- 画面：AIアプリの実行 ----------

// 会話を区別するID。crypto.randomUUID は HTTPS か localhost でしか使えないので、
// LAN の http://（IPアドレス）で開いたときは getRandomValues で作る
function newId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; b[8] = (b[8] & 0x3f) | 0x80;
  const x = [...b].map(v => v.toString(16).padStart(2, '0')).join('');
  return `${x.slice(0, 8)}-${x.slice(8, 12)}-${x.slice(12, 16)}-${x.slice(16, 20)}-${x.slice(20)}`;
}

async function showApp(id) {
  const app = await api(`/api/apps/${id}`);
  const format = app.request_format;
  const canContinue = Object.prototype.hasOwnProperty.call(format, 'conversation_history');
  const form = buildForm(format);
  const result = h('div');
  const history = h('ul', { class: 'history' });
  const status = h('div');
  let continueFrom = null;   // 「会話を続ける」で続ける元の実行
  let activeSession = null;  // 続けて質問している会話の sessionId
  const runBtn = h('button', { type: 'submit' }, '実行');
  const contBanner = h('div');
  form.prepend(contBanner);
  form.append(h('div', { class: 'row' }, runBtn, status));

  // 質問を書く欄（最初のテキスト入力）
  const mainField = () => [...form.querySelectorAll('textarea, input[type=text]')]
    .find(el => !el.closest('[hidden]') && !el.hidden && el.offsetParent !== null);

  function setContinue(run, { focus = true } = {}) {
    continueFrom = run;
    const q = String(run.inputs?.question ?? run.inputs?.instruction ?? run.inputs?.text ?? '').slice(0, 40);
    contBanner.replaceChildren(h('div', { class: 'note ok row' },
      h('span', {}, `前の答え${q ? `（「${q}」）` : ''}に続けて質問します。前のやりとりも一緒に送ります。`),
      h('button', { class: 'sub', type: 'button', onclick: clearContinue }, '新しい質問にする')));
    runBtn.textContent = '続けて質問';
    const el = mainField();
    if (el) { el.value = ''; if (focus) { el.focus(); el.scrollIntoView({ behavior: 'smooth', block: 'center' }); } }
  }

  function clearContinue() {
    continueFrom = null;
    activeSession = null;
    contBanner.replaceChildren();
    runBtn.textContent = '実行';
  }

  form.addEventListener('submit', (ev) => {
    ev.preventDefault();
    // ここで思わぬエラーが起きても、何も起きないように見えないよう画面に出す
    submitRun().catch(e => { runBtn.disabled = false; status.replaceChildren(fail(e)); });
  });

  async function submitRun() {
    const { data, files, errors } = await collectInputs(form, format, app.system_prompt_key || 'system_prompt');
    if (errors.length) { status.replaceChildren(h('div', { class: 'note err' }, errors.join('\n'))); return; }
    const inputs = { ...data };
    if (files.length) inputs.files = files;
    let sessionId;
    if (continueFrom) {
      const prev = continueFrom;
      inputs.conversation_histories = [
        ...(prev.inputs?.conversation_histories ?? []),
        { input: JSON.stringify(prev.inputs), output: prev.result?.outputs ?? '', createdDate: String(Math.round(prev.created_at * 1000)) },
      ];
      sessionId = prev.session_id || newId();
      activeSession = sessionId;
    }
    runBtn.disabled = true;
    status.replaceChildren(h('span', { class: 'muted' }, '実行しています…'));
    try {
      const run = await api(`/api/apps/${id}/invoke`, { method: 'POST', body: { inputs, sessionId } });
      status.replaceChildren();
      renderRun(run);
      loadHistory();
    } catch (e) { status.replaceChildren(fail(e)); }
    finally { runBtn.disabled = false; }
  }

  function renderRun(run) {
    clearTimeout(pollTimer);
    // 続けて質問した答えが返ったら、次の質問はその答えに続ける（3回目以降も話がつながるように）
    if (canContinue && run.status === 'COMPLETED' && activeSession && run.session_id === activeSession
        && continueFrom?.id !== run.id) {
      setContinue(run, { focus: false });
    }
    const r = run.result || {};
    const artifacts = (r.artifacts || []).filter(a => a && (a.content || a.contents));
    result.replaceChildren(h('div', { class: 'card' },
      h('div', { class: 'row' }, h('strong', {}, '結果'), h('span', { class: `badge ${run.status}` }, run.status),
        run.http_status ? h('span', { class: 'muted' }, `HTTP ${run.http_status}`) : null,
        run.elapsed_seconds !== undefined ? h('span', { class: 'muted' }, `${run.elapsed_seconds}秒`) : null),
      PENDING.includes(run.status) ? h('p', { class: 'muted' }, r.progress || '処理を待っています…（自動で更新します）') : null,
      run.error ? h('div', { class: PENDING.includes(run.status) ? 'note warn' : 'note err' }, run.error) : null,
      r.outputs !== undefined && run.status !== 'ERROR' ? md(r.outputs) : null,
      artifacts.length ? h('div', { class: 'artifact' }, h('h2', {}, '成果物'), artifacts.map(a => {
        const b64 = a.content || a.contents;
        const name = a.display_name || 'file';
        const ext = (name.split('.').pop() || '').toLowerCase();
        const isImg = ['png', 'jpg', 'jpeg', 'gif', 'webp'].includes(ext);
        return h('div', {},
          isImg ? h('img', { src: `data:image/${ext === 'jpg' ? 'jpeg' : ext};base64,${b64}`, alt: name }) : null,
          h('a', { href: `data:application/octet-stream;base64,${b64}`, download: name }, `${name} をダウンロード`),
          isImg ? null : h('span', { class: 'note warn' }, '本物の源内は成果物をすべて画像として表示するため、このファイルは壊れた画像になります。本番では画像だけを返してください。'),
          a.contents && !a.content ? h('span', { class: 'desc' }, '「contents」で返っています。源内の画面は「content」を読みます（保存時は両方受け付けます）。') : null);
      })) : null,
      run.status === 'COMPLETED' && canContinue
        ? h('button', { class: 'sub', type: 'button', onclick: () => setContinue(run) },
            continueFrom?.id === run.id ? '続けて質問しています' : '会話を続ける') : null,
      h('details', {}, h('summary', {}, '送ったJSON'), h('pre', { class: 'json' }, JSON.stringify(shorten({ inputs: run.inputs }), null, 2))),
      h('details', {}, h('summary', {}, '受け取ったJSON'), h('pre', { class: 'json' }, JSON.stringify(shorten(run.result), null, 2))),
    ));
    if (PENDING.includes(run.status)) {
      pollTimer = setTimeout(async () => {
        if (!location.hash.startsWith(`#/apps/${id}`)) return;
        try { renderRun(await api(`/api/runs/${run.id}`)); loadHistory(); } catch (e) { result.append(fail(e)); }
      }, 3000);
    }
  }

  async function loadHistory() {
    const runs = await api(`/api/apps/${id}/runs`);
    history.replaceChildren(...(runs.length ? runs.map(run => h('li', {},
      h('button', { class: 'sub', type: 'button', onclick: () => renderRun(run) }, fmtDate(run.created_at)), ' ',
      h('span', { class: `badge ${run.status}` }, run.status), ' ',
      h('span', { class: 'muted' }, String(run.inputs?.instruction ?? run.inputs?.question ?? '').slice(0, 40)))) : [h('li', { class: 'muted' }, 'まだありません。')]));
  }

  render(
    h('div', { class: 'row' }, h('h1', {}, app.name), h('a', { class: 'btn sub', href: `#/apps/${id}/edit` }, '設定')),
    app.description ? h('p', {}, app.description) : null,
    app.howto ? h('details', { open: true }, h('summary', {}, '使い方'), md(app.howto)) : null,
    app.warnings.length ? h('div', { class: 'note warn' }, '本物の源内に登録するときの注意：', h('ul', {}, app.warnings.map(w => h('li', {}, w)))) : null,
    h('div', { class: 'card' }, form),
    result,
    h('h2', {}, '実行履歴'), history,
  );
  loadHistory();
}

// ---------- 画面：AIアプリの登録・編集 ----------

async function showEdit(id) {
  const app = id ? await api(`/api/apps/${id}`) : null;
  const f = (name, label, attrs = {}, desc) => h('label', { class: 'field' }, h('span', { class: 't' }, label),
    desc ? h('span', { class: 'desc' }, desc) : null, h(attrs.tag || 'input', { name, type: 'text', ...attrs, tag: null }));
  const form = h('form', {},
    f('name', '名前', { required: true, value: app?.name }),
    f('description', '概要', { value: app?.description }),
    f('howto', '使い方（Markdown）', { tag: 'textarea' }),
    f('endpoint', 'APIエンドポイント', { type: 'url', required: true, value: app?.endpoint, placeholder: 'http://sample-app:8000/invoke' },
      '同期なら /invoke、非同期なら /requests/ で終わるURL。ホスト名は .env の EXAPP_ALLOWED_HOSTS に入っている必要があります。'),
    f('api_key', 'APIキー', { type: 'password', autocomplete: 'off', placeholder: app?.has_api_key ? '（設定済み。変えるときだけ入力）' : '' },
      'x-api-key ヘッダーで送ります。この画面には二度と表示しません。'),
    f('system_prompt_key', 'システムプロンプトのキー名（任意）', { value: app?.system_prompt_key, placeholder: 'system_prompt' },
      'このキーの値に {{キー名}} と書くと、他の入力値で置き換えて送ります。'),
    f('request_format', 'リクエスト形式（JSON）', { tag: 'textarea', class: 'code', spellcheck: 'false' }),
  );
  form.elements.howto.value = app?.howto ?? '';
  form.elements.request_format.value = app ? JSON.stringify(app.request_format, null, 2) : '{\n}';
  const preview = h('div');
  const msg = h('div');

  function updatePreview() {
    try {
      const fmt = JSON.parse(form.elements.request_format.value || '{}');
      preview.replaceChildren(h('p', { class: 'muted' }, '利用者に見えるフォーム（プレビュー）'), buildForm(fmt));
    } catch (e) { preview.replaceChildren(h('div', { class: 'note err' }, `JSONの形が正しくありません: ${e.message}`)); }
  }
  form.elements.request_format.addEventListener('input', updatePreview);

  const loadSample = async () => {
    const sample = await fetch('/static/samples/summarize.json').then(r => r.json());
    form.elements.name.value ||= '文書要約（サンプル）';
    form.elements.description.value ||= '貼り付けた文章やテキストファイルを要約します。';
    form.elements.howto.value ||= '「本文」に文章を貼るか、テキストファイルを選んで「実行」を押します。';
    form.elements.endpoint.value ||= 'http://sample-app:8000/invoke';
    form.elements.request_format.value = JSON.stringify(sample, null, 2);
    updatePreview();
    msg.replaceChildren(h('div', { class: 'note ok' }, 'サンプルを読み込みました。APIキーには .env の SAMPLE_APP_API_KEY と同じ値を入れてください。'));
  };

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    let fmt;
    try { fmt = JSON.parse(form.elements.request_format.value); }
    catch (e) { msg.replaceChildren(h('div', { class: 'note err' }, `リクエスト形式のJSONが正しくありません: ${e.message}`)); return; }
    const body = {
      name: form.elements.name.value, description: form.elements.description.value, howto: form.elements.howto.value,
      endpoint: form.elements.endpoint.value.trim(), api_key: form.elements.api_key.value || null,
      system_prompt_key: form.elements.system_prompt_key.value.trim(), request_format: fmt,
    };
    try {
      const saved = await api(id ? `/api/apps/${id}` : '/api/apps', { method: id ? 'PUT' : 'POST', body });
      location.hash = `#/apps/${saved.id}`;
    } catch (e) { msg.replaceChildren(fail(e)); }
  });

  render(
    h('h1', {}, id ? 'AIアプリの設定' : 'AIアプリを登録'),
    h('div', { class: 'row' },
      h('button', { class: 'sub', type: 'button', onclick: loadSample }, 'サンプル（文書要約）を読み込む'),
      id ? h('button', { class: 'danger', type: 'button', onclick: async () => {
        if (!confirm('このAIアプリと実行履歴を削除します。元に戻せません。よろしいですか？')) return;
        await api(`/api/apps/${id}`, { method: 'DELETE' }); location.hash = '#/';
      } }, '削除') : null),
    msg,
    h('div', { class: 'cols' }, h('div', {}, form, h('button', { type: 'button', onclick: () => form.requestSubmit() }, '保存')), h('div', { class: 'card' }, preview)),
  );
  updatePreview();
}

// ---------- 画面：チャット ----------

const chatState = { messages: [], provider: null, model: null, system: '' };

async function showChat() {
  const info = await api('/api/llm');
  chatState.provider ||= info.provider;
  const providerSel = h('select', {}, h('option', { value: 'ollama' }, 'Ollama（メインPC）'),
    h('option', { value: 'gemini' }, info.gemini_configured ? 'Gemini API' : 'Gemini API（キー未設定）'));
  providerSel.value = chatState.provider;
  const modelSel = h('select');
  const systemBox = h('textarea', { placeholder: 'システムプロンプト（任意）', rows: 2 });
  systemBox.value = chatState.system;
  const log = h('div', { class: 'chat' });
  const box = h('textarea', { placeholder: 'メッセージ（Ctrl+Enter で送信）', rows: 3 });
  const sendBtn = h('button', { type: 'button' }, '送信');
  const msg = h('div');

  async function loadModels() {
    chatState.provider = providerSel.value;
    modelSel.replaceChildren(h('option', {}, '読み込み中…'));
    try {
      const { models } = await api(`/api/llm/models?provider=${encodeURIComponent(providerSel.value)}`);
      const def = providerSel.value === 'gemini' ? info.gemini_model : info.ollama_model;
      const list = models.length ? models : [def];
      modelSel.replaceChildren(...list.map(m => h('option', { value: m }, m)));
      modelSel.value = list.includes(chatState.model) ? chatState.model : (list.includes(def) ? def : list[0]);
      chatState.model = modelSel.value;
      msg.replaceChildren();
    } catch (e) { modelSel.replaceChildren(); msg.replaceChildren(fail(e)); }
  }
  providerSel.addEventListener('change', () => { chatState.model = null; loadModels(); });
  modelSel.addEventListener('change', () => { chatState.model = modelSel.value; });
  systemBox.addEventListener('input', () => { chatState.system = systemBox.value; });

  function draw() {
    log.replaceChildren(...chatState.messages.map(m =>
      m.role === 'user' ? h('div', { class: 'msg user' }, m.content) : h('div', { class: 'msg assistant' }, md(m.content))));
  }

  async function send() {
    const text = box.value.trim();
    if (!text) return;
    chatState.messages.push({ role: 'user', content: text });
    box.value = ''; draw();
    sendBtn.disabled = true; msg.replaceChildren(h('span', { class: 'muted' }, '考えています…'));
    try {
      const r = await api('/api/chat', { method: 'POST', body: { messages: chatState.messages, provider: providerSel.value, model: modelSel.value, system: systemBox.value } });
      chatState.messages.push({ role: 'assistant', content: r.content });
      msg.replaceChildren();
    } catch (e) { chatState.messages.pop(); box.value = text; msg.replaceChildren(fail(e)); }
    finally { sendBtn.disabled = false; draw(); }
  }
  sendBtn.addEventListener('click', send);
  box.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } });

  render(
    h('h1', {}, 'チャット'),
    h('div', { class: 'row' }, providerSel, modelSel,
      h('button', { class: 'sub', type: 'button', onclick: () => { chatState.messages = []; draw(); } }, '新しい会話')),
    h('div', { style: 'margin-top:8px' }, systemBox),
    h('div', { class: 'card' }, log),
    box, h('div', { class: 'row', style: 'margin-top:8px' }, sendBtn, msg),
  );
  draw();
  loadModels();
}

// ---------- 画面の切り替え ----------

async function route() {
  clearTimeout(pollTimer);
  const parts = location.hash.replace(/^#\/?/, '').split('/');
  try {
    if (parts[0] === 'chat') await showChat();
    else if (parts[0] === 'apps' && parts[1] === 'new') await showEdit(null);
    else if (parts[0] === 'apps' && parts[1] && parts[2] === 'edit') await showEdit(parts[1]);
    else if (parts[0] === 'apps' && parts[1]) await showApp(parts[1]);
    else await showHome();
  } catch (e) { render(fail(e)); }
}
window.addEventListener('hashchange', route);
route();
