'use strict';
// Интерфейс ИУС СТП: вход, портал клиента, рабочее место инженера, отчёты, уведомления.
// Цвета источников: клиент — синий, инженер — зелёный, ИИ — фиолетовый (предложение, ещё не применено), система — серый.

const $ = id => document.getElementById(id);
let S = null;            // сессия: пользователь и справочники
let busy = false;
let timer = null;

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === 'class') el.className = v;
    else if (k === 'tip') el.dataset.tip = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c != null && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}

// ---------------------------------------------------------------- подсказки при наведении
const TIP = h('div', {id: 'tip', role: 'tooltip'});
function showTip(el) {
  TIP.textContent = el.dataset.tip;
  TIP.classList.add('show');
  const r = el.getBoundingClientRect(), t = TIP.getBoundingClientRect();
  let x = Math.min(Math.max(8, r.left + r.width / 2 - t.width / 2), innerWidth - t.width - 8);
  let y = r.top - t.height - 8;
  if (y < 8) y = r.bottom + 8;
  TIP.style.left = x + 'px'; TIP.style.top = y + 'px';
}
document.addEventListener('mouseover', e => { const el = e.target.closest('[data-tip]'); if (el) showTip(el); else TIP.classList.remove('show'); });
document.addEventListener('focusin', e => { const el = e.target.closest('[data-tip]'); if (el) showTip(el); });
document.addEventListener('focusout', () => TIP.classList.remove('show'));
document.addEventListener('scroll', () => TIP.classList.remove('show'), true);
const info = text => h('span', {class: 'info', tabindex: 0, tip: text, 'aria-label': text}, '?');

function toast(text) {
  const t = $('toast'); t.textContent = text; t.classList.add('show');
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('show'), 3500);
}

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {cache: 'no-store'} :
    {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const data = await r.json().catch(() => ({}));
  // Сессия истекла во время работы — показать вход один раз, без повторного запроса сессии.
  if (r.status === 401 && path !== '/api/login' && path !== '/api/session') { S = null; clearInterval(timer); loginView(); throw Error('Нужен вход'); }
  if (!r.ok) throw Error(data.message || 'Запрос не выполнен');
  return data;
}

// ---------------------------------------------------------------- справочные функции
const tz = () => S.sla['ORG-A'].tz;
const fmt = (s, opts) => s ? new Date(s * 1000).toLocaleString('ru-RU', {timeZone: tz(), day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', ...opts}) : '—';
const has = role => S && S.roles.includes(role);
const STATUS = {
  'Waiting for support': {cls: 'st-support', ru: 'ждёт поддержку', tip: 'Waiting for support — ход за поддержкой: нужен ответ инженера.'},
  'Waiting for customer': {cls: 'st-customer', ru: 'ждёт клиента', tip: 'Waiting for customer — инженер ответил, ждём реакции клиента. Через 3 рабочих дня без ответа заявку можно закрыть (BR-19).'},
  'Closed': {cls: 'st-closed', ru: 'закрыта', tip: 'Closed — заявка закрыта. Клиент может возобновить её в течение 2 недель (BR-20).'},
};
const statusPill = s => h('span', {class: 'pill ' + STATUS[s].cls, tip: STATUS[s].tip}, s);
const PRIO_TIP = p => `Приоритет ${p}: первый ответ за ${S.sla['ORG-A'].norms[p]} ч по договору SLA (ORG-A, рабочие часы).`;
const prioPill = p => h('span', {class: 'pill ' + p, tip: PRIO_TIP(p)}, p);

function left(seconds) {
  const m = Math.ceil(Math.abs(seconds) / 60);
  const d = Math.floor(m / 1440), hh = Math.floor(m % 1440 / 60), mm = m % 60;
  return (d ? d + ' д ' : '') + (d || hh ? hh + ' ч ' : '') + mm + ' мин';
}

function slaState(t) {
  if (t.answered) return t.answered <= t.deadline ? ['done', 'ответ в срок'] : ['late-done', 'ответ с опозданием'];
  if (t.status === 'Closed') return ['done', 'закрыта'];
  const rest = t.deadline - Date.now() / 1000;
  if (rest <= 0) return ['late', 'просрочено на ' + left(rest)];
  return [rest <= 3600 ? 'warn' : 'ok', 'осталось ' + left(rest)];
}
const SLA_TIP = 'Срок первого ответа по SLA. Зелёный — больше часа, жёлтый — меньше часа (уже ушло предупреждение), красный — срок истёк (ушло письмо о нарушении).';
const slaBadge = t => { const [c, text] = slaState(t); return h('span', {class: 'sla ' + c, tip: SLA_TIP}, text); };

function hoursLabel(org) {
  const c = S.sla[org];
  return c.hours === 'working' ? `рабочие часы ${c.start}:00–${c.end}:00 МСК` : 'календарные часы';
}

function stepper(status) {
  const steps = [['Регистрация', 'Заявка получила номер ES-XXXX, исполнитель Unassigned, срок первого ответа.'],
    ['Waiting for support', STATUS['Waiting for support'].tip], ['Waiting for customer', STATUS['Waiting for customer'].tip], ['Closed', STATUS['Closed'].tip]];
  const current = status === 'Waiting for support' ? 1 : status === 'Waiting for customer' ? 2 : 3;
  return h('ol', {class: 'stepper', 'aria-label': 'Жизненный цикл заявки'}, steps.map(([name, tip], i) =>
    h('li', {class: i < current ? 'past' : i === current ? 'now' : '', tip, tabindex: 0, 'aria-current': i === current ? 'step' : false}, name)));
}

function meter(p, label = 'уверенность') {
  if (p == null) return h('small', {class: 'muted'}, 'шаблон, модель не вызывалась');
  const bar = h('span', {class: 'meter-fill' + (p < 0.6 ? ' low' : '')});
  bar.style.width = Math.round(p * 100) + '%';
  return h('span', {class: 'meter', tip: 'Уверенность модели от 0 до 1. Ниже 0,6 — только подсказка, решение за инженером.'}, h('span', {class: 'meter-track'}, bar), h('small', {}, `${label} ${p.toFixed(2).replace('.', ',')}`));
}

function section(title, tip, ...children) {
  return h('section', {class: 'card'}, h('h2', {class: 'sec'}, title, tip ? info(tip) : null), ...children);
}

function pageHead(title, text, ...extra) {
  return h('div', {class: 'page-head'}, h('div', {}, h('h1', {}, title), h('p', {class: 'muted'}, text)), ...extra);
}

// ---------------------------------------------------------------- маршрутизация
const VIEWS = [
  {hash: '#/portal', title: 'Портал клиента', role: 'client', render: portal, tip: 'Так сервис видит клиент: создать обращение, следить за статусом, ответить инженеру.'},
  {hash: '#/queue', title: 'Рабочее место инженера', role: 'engineer', render: queue, tip: 'Очередь заявок всех клиентов, предложения ИИ-ассистента и ответы клиенту.'},
  {hash: '#/reports', title: 'Отчёты и KPI', role: 'head', alt: 'engineer', render: reportsView, tip: 'Отчёты из исходного процесса (ФТ-27…29), показатели SLA и качество ИИ-ассистента.'},
  {hash: '#/ai', title: 'ИИ-ассистент', role: 'admin', alt: 'head', render: aiView, tip: 'Выключатели ассистента и функций А1–А4, порог уверенности, бюджет и еженедельный мониторинг качества (ИИ-08, ИИ-10, ИИ-12).'},
  {hash: '#/notifications', title: 'Уведомления', role: 'engineer', render: notificationsView, tip: 'Письма и сообщения Slack, которые система отправила по правилам исходного процесса.'},
];

function nav() {
  const allowed = VIEWS.filter(v => has(v.role) || (v.alt && has(v.alt)));
  const current = location.hash.split('/').slice(0, 2).join('/');
  $('nav').replaceChildren(...allowed.map(v => h('a', {href: v.hash, tip: v.tip, 'aria-current': current === v.hash ? 'page' : false}, v.title)));
  $('who').replaceChildren(h('span', {tip: 'Роли: ' + S.roles.map(r => ({client: 'клиент', engineer: 'инженер', head: 'руководитель'})[r]).join(', ')}, S.name), S.local ? '' : h('button', {onclick: logout}, 'Выйти'));
  return allowed;
}

async function route() {
  clearInterval(timer);
  TIP.classList.remove('show');
  if (!S) {
    try { S = await api('/api/session'); } catch { return loginView(); }
  }
  const allowed = nav();
  const current = location.hash.split('/').slice(0, 2).join('/');
  const view = allowed.find(v => v.hash === current) || allowed.find(v => v.role === 'engineer') || allowed[0];
  if (!view) return $('view').replaceChildren(h('p', {class: 'blank'}, 'Для вашей учётной записи нет доступных разделов.'));
  if (view.hash !== current) { history.replaceState(null, '', view.hash); nav(); }
  document.title = view.title + ' · СТП';
  await view.render(location.hash.split('/')[2]);
}

window.addEventListener('hashchange', route);
window.addEventListener('DOMContentLoaded', () => { document.body.append(TIP); route(); });

// ---------------------------------------------------------------- вход
function loginView() {
  $('nav').replaceChildren(); $('who').replaceChildren();
  document.title = 'Вход · СТП';
  if (window.top !== window.self) {
    return $('view').replaceChildren(h('div', {class: 'login'}, h('div', {class: 'card stack'},
      h('h1', {}, 'Служба технической поддержки'),
      h('p', {}, 'Сервис открывается в отдельной вкладке: так браузер сохранит вход.'),
      h('a', {href: location.href, target: '_blank', rel: 'noopener'}, h('button', {class: 'primary'}, 'Открыть сервис')))));
  }
  const err = h('p', {class: 'error', role: 'alert'});
  const login = h('input', {id: 'login', autocomplete: 'username', required: true});
  const pass = h('input', {id: 'password', type: 'password', autocomplete: 'current-password', required: true});
  const form = h('form', {class: 'card', onsubmit: async e => {
    e.preventDefault(); err.textContent = '';
    try { await api('/api/login', {login: login.value.trim(), password: pass.value.trim()}); }
    catch (x) { err.textContent = x.message; return; }
    try { S = await api('/api/session'); }
    catch { S = null; err.textContent = 'Пароль принят, но браузер не сохранил вход (cookie). Откройте сервис по прямой ссылке в обычной вкладке и разрешите cookie для этого сайта.'; return; }
    pass.value = ''; await route();
  }},
    h('h1', {}, 'Вход'),
    h('p', {class: 'muted'}, 'Демонстрационный сервис обработки обращений в службу технической поддержки.'),
    h('label', {class: 'label', for: 'login'}, 'Логин'), login,
    h('label', {class: 'label', for: 'password'}, 'Пароль'), pass,
    err, h('button', {class: 'primary wide', type: 'submit'}, 'Войти'),
    h('div', {class: 'legend'},
      h('b', {}, 'В сервисе четыре раздела'),
      h('p', {}, 'Портал клиента — создать обращение и следить за ним.'),
      h('p', {}, 'Рабочее место инженера — очередь, предложения ИИ, ответы.'),
      h('p', {}, 'Отчёты и KPI, уведомления — для контроля сроков и качества.')));
  $('view').replaceChildren(h('div', {class: 'login'}, form));
  login.focus();
}

async function logout() {
  await api('/api/logout', {}).catch(() => {});
  S = null; history.replaceState(null, '', '#/'); loginView();
}

// ---------------------------------------------------------------- общая лента сообщений
const ROLE = {client: 'Клиент', engineer: 'Инженер'};
function thread(messages, skipFirst) {
  const list = skipFirst ? messages.slice(1) : messages;
  if (!list.length) return null;
  return h('div', {class: 'thread'}, list.map(m => h('div', {class: 'msg ' + m.role},
    h('div', {class: 'msg-head'}, h('span', {class: 'who-tag ' + m.role}, ROLE[m.role]), h('b', {}, m.author), h('small', {}, fmt(m.at))),
    h('p', {}, m.text))));
}

function clientMessage(t) {
  const first = t.messages[0];
  return h('article', {class: 'origin'},
    h('div', {class: 'msg-head'}, h('span', {class: 'who-tag client'}, 'Клиент'), h('b', {}, t.author_name + ' · ' + t.org), h('small', {}, fmt(t.registered))),
    h('h3', {}, t.title),
    h('p', {}, first ? first.text : t.body));
}

// ---------------------------------------------------------------- портал клиента
function nextStep(t) {
  if (t.status === 'Closed') {
    const until = t.closed + 14 * 86400;
    return Date.now() / 1000 <= until ? `Заявка закрыта (${t.close_reason}). Если проблема вернулась, её можно возобновить до ${fmt(until)}.` : `Заявка закрыта (${t.close_reason}).`;
  }
  if (t.status === 'Waiting for customer') return 'Инженер ответил. Напишите ответ или отметьте, помогло ли решение.';
  return t.answered ? 'Ваше сообщение передано инженеру, он ответит в этой заявке.' : `Инженер ответит до ${fmt(t.deadline)} (${hoursLabel(t.org)}).`;
}

async function portal(selected) {
  const sel = (id, items, value) => h('select', {id}, items.map(i => h('option', {value: i, selected: i === value}, i)));
  const contract = S.sla[S.org];
  const prio = sel('prio', S.priorities, 'P3');
  const hint = h('p', {class: 'hint'});
  const showHint = () => hint.textContent = `Первый ответ — не позже чем через ${contract.norms[prio.value]} ч (${hoursLabel(S.org)}).`;
  prio.addEventListener('change', showHint); showHint();
  const title = h('input', {id: 'title', maxlength: 200, required: true, placeholder: 'Например: не открывается отчёт после обновления'});
  const body = h('textarea', {id: 'body', maxlength: 4000, required: true, placeholder: 'Что произошло, когда, какой текст ошибки на экране'});
  const topic = sel('topic', S.topics), type = sel('type', S.types, 'Ошибка');
  const field = (id, label, tip, input) => h('div', {class: 'field'}, h('label', {class: 'label', for: id}, label, info(tip)), input);
  const form = h('form', {class: 'card form', onsubmit: async e => {
    e.preventDefault();
    if (busy) return; busy = true;
    try {
      const r = await api('/api/tickets', {title: title.value, body: body.value, topic: topic.value, type: type.value, priority: prio.value});
      toast(r.message); title.value = ''; body.value = '';
      location.hash = '#/portal/' + r.id;
    } catch (x) { toast(x.message); } finally { busy = false; }
  }},
    h('h2', {class: 'sec'}, 'Новое обращение', info('После отправки заявка получит номер ES-XXXX, статус «Waiting for support» и исполнителя «Unassigned». Инженеры получат письмо и сообщение в Slack.')),
    field('title', 'Тема', 'Коротко, в одну строку: что не работает.', title),
    h('div', {class: 'two'},
      field('topic', 'Категория', 'По категории ассистент подберёт статью базы знаний для первого вопроса инженера.', topic),
      field('type', 'Тип обращения', 'Справочник типов из исходного процесса (ASM-11). Инженер может исправить тип.', type)),
    field('prio', 'Приоритет', 'От приоритета зависит срок первого ответа по договору SLA вашей организации.', prio), hint,
    field('body', 'Описание', 'Чем подробнее описание, тем точнее первый ответ. Пароли не указывайте.', body),
    h('div', {class: 'row spread'}, h('small', {}, S.name + ' · ' + S.org), h('button', {class: 'primary', type: 'submit', tip: 'Отправить обращение в поддержку'}, 'Send')));
  const side = h('section', {class: 'stack'});
  const mailBox = h('div', {class: 'stack-s'});
  $('view').replaceChildren(
    pageHead('Портал клиента', 'Создайте обращение и следите за ответом поддержки. Здесь видны заявки вашей организации и письма, которые она получила.'),
    h('div', {class: 'portal'}, h('div', {class: 'stack'}, form, section('Письма клиенту', 'Письма, которые получают сотрудники вашей организации: регистрация заявки, ответ инженера, закрытие.', mailBox)), side));
  const fresh = t => t.status === 'Waiting for customer' && t.last_role === 'engineer';
  const load = async () => {
    const [rows, mail] = await Promise.all([api('/api/tickets?view=client'), api('/api/notifications?view=client')]);
    if (P.scope === null) P.scope = rows.some(t => t.mine) ? 'mine' : 'all';
    const search = h('input', {type: 'search', placeholder: 'Номер или тема', value: P.search, 'aria-label': 'Поиск по заявкам'});
    const scope = h('div', {class: 'seg', role: 'group', 'aria-label': 'Какие заявки показать'},
      [['mine', 'Мои'], ['all', 'Вся организация'], ['answer', 'Есть ответ']].map(([v, l]) =>
        h('button', {type: 'button', class: P.scope === v ? 'on' : '', 'aria-pressed': P.scope === v ? 'true' : 'false', onclick: () => { P.scope = v; load(); }}, l)));
    const listBox = h('div', {class: 'mine'});
    const draw = () => {
      const q = P.search.trim().toLowerCase();
      const shown = rows.filter(t => (P.scope === 'mine' ? t.mine : P.scope === 'answer' ? fresh(t) : true) && (!q || (t.id + ' ' + t.title).toLowerCase().includes(q)));
      listBox.replaceChildren(...(shown.length ? shown.slice(0, 60).map(t => h('a', {href: '#/portal/' + t.id, class: 'item' + (fresh(t) ? ' fresh' : ''), 'aria-current': t.id === selected ? 'true' : false},
        h('div', {class: 'row spread'}, h('span', {class: 'row'}, h('b', {}, t.id), prioPill(t.priority)), statusPill(t.status)),
        h('strong', {}, t.title),
        h('div', {class: 'row spread'}, h('small', {}, t.author_name), fresh(t) ? h('span', {class: 'new-chip', tip: 'Инженер ответил — нужен ваш ответ или оценка решения'}, 'новый ответ инженера') :
          h('small', {}, t.status === 'Closed' ? 'закрыта: ' + t.close_reason : t.answered ? 'ждёт инженера' : 'ответ до ' + fmt(t.deadline)))))
        : [h('p', {class: 'blank'}, P.scope === 'mine' ? 'У вас пока нет обращений. Заполните форму и нажмите «Send» или откройте «Вся организация».' : 'Нет заявок по этим условиям.')]));
    };
    search.addEventListener('input', () => { P.search = search.value; draw(); });
    draw();
    const waiting = rows.filter(fresh).length;
    const parts = [section('Обращения организации', 'Заявки сотрудников вашей организации. «Мои» — созданные вами, «Есть ответ» — инженер ответил и ждёт вашей реакции.',
      h('div', {class: 'row spread'}, scope, waiting ? h('button', {type: 'button', class: 'new-chip', onclick: () => { P.scope = 'answer'; load(); }, tip: 'Показать заявки, где инженер ответил и ждёт реакции клиента'}, 'ждут ответа клиента: ' + waiting) : null), search, listBox)];
    if (selected) parts.unshift(await clientTicket(selected));
    side.replaceChildren(...parts);
    mailBox.replaceChildren(...(mail.length ? mail.slice(0, 6).map(n => h('div', {class: 'mail'},
      h('div', {class: 'row spread'}, h('b', {}, n.kind), h('small', {}, fmt(n.at))),
      h('small', {}, 'Кому: ' + n.recipients + ' · ', h('a', {href: '#/portal/' + n.ticket}, n.ticket)),
      h('p', {}, n.text.split('\n').slice(1).join(' ') || n.text))) : [h('p', {class: 'blank'}, 'Писем пока нет.')]));
  };
  await load();
  timer = setInterval(() => { if (!document.hidden && !document.activeElement?.matches('textarea,input')) load().catch(() => {}); }, 20000);
}

async function clientTicket(id) {
  let t;
  try { t = await api('/api/tickets/' + id + '?view=client'); } catch (x) { return h('p', {class: 'blank'}, x.message); }
  const text = h('textarea', {placeholder: 'Сообщение инженеру', maxlength: 2000});
  const act = (action, needText) => async () => {
    if (needText && !text.value.trim()) return toast('Напишите сообщение');
    try { await api(`/api/tickets/${id}/client`, {action, text: text.value}); toast('Готово'); route(); } catch (x) { toast(x.message); }
  };
  const buttons = [];
  if (t.status === 'Waiting for customer') buttons.push(
    h('button', {class: 'primary', onclick: act('Помогло'), tip: 'Решение помогло — заявка закроется с причиной «решено» (BR-22).'}, 'Помогло, закрыть'),
    h('button', {onclick: act('Не помогло'), tip: 'Заявка вернётся инженеру на повторную диагностику (BR-21).'}, 'Не помогло'));
  if (t.status !== 'Closed') buttons.push(h('button', {onclick: act('Ответ', true), tip: 'Сообщение увидит инженер; статус станет «Waiting for support».'}, 'Отправить сообщение'));
  const reopen = t.status === 'Closed' && Date.now() / 1000 - t.closed <= 14 * 86400;
  return h('article', {class: 'card stack'},
    h('div', {class: 'row spread'}, h('div', {class: 'row'}, h('b', {}, t.id), prioPill(t.priority), statusPill(t.status)), h('a', {href: '#/portal'}, 'Закрыть карточку')),
    h('h2', {}, t.title), stepper(t.status),
    h('p', {class: 'next'}, h('b', {}, 'Что дальше: '), nextStep(t)),
    thread(t.messages),
    t.status === 'Closed' ? (reopen ? h('div', {class: 'stack'}, text, h('button', {onclick: act('Возобновить'), tip: 'Заявка вернётся в статус «Waiting for support», исполнитель сохранится (ASM-04).'}, 'Возобновить заявку')) : null) :
      h('div', {class: 'stack'}, text, h('div', {class: 'row'}, buttons)));
}

const P = {scope: null, search: ''};

// ---------------------------------------------------------------- рабочее место инженера
const Q = {search: '', status: 'open', priority: '', mine: false, ai: false, rows: []};

async function queue(selected) {
  const search = h('input', {type: 'search', placeholder: 'Номер, тема, организация', value: Q.search, 'aria-label': 'Поиск'});
  const status = h('select', {'aria-label': 'Статус', tip: 'Фильтр по статусу заявки'}, [['open', 'Открытые'], ['Waiting for support', 'Ждут поддержку'], ['Waiting for customer', 'Ждут клиента'], ['Closed', 'Закрытые'], ['', 'Все']].map(([v, l]) => h('option', {value: v, selected: Q.status === v}, l)));
  const prio = h('select', {'aria-label': 'Приоритет', tip: 'Фильтр по приоритету'}, [['', 'Все приоритеты'], ...S.priorities.map(p => [p, p])].map(([v, l]) => h('option', {value: v, selected: Q.priority === v}, l)));
  const check = (key, label, tip) => { const box = h('input', {type: 'checkbox', checked: Q[key]}); box.addEventListener('change', () => { Q[key] = box.checked; draw(); }); return h('label', {class: 'check', tip}, box, label); };
  const count = h('span', {class: 'pill', tip: 'Показано / всего заявок'});
  const list = h('div', {class: 'queue', role: 'list'});
  const detail = h('section', {class: 'workspace', id: 'detail'});
  $('view').replaceChildren(
    pageHead('Рабочее место инженера', 'Слева — очередь заявок всех клиентов, справа — выбранная заявка: обращение, предложения ИИ и ваш ответ.'),
    h('div', {class: 'split'},
      h('aside', {class: 'card list'},
        h('div', {class: 'filters'}, h('div', {class: 'row spread'}, h('h2', {class: 'sec'}, 'Очередь', info('Сначала заявки, которые ждут поддержку, затем по ближайшему сроку SLA.')), count),
          search, h('div', {class: 'row'}, status, prio),
          h('div', {class: 'row'}, check('mine', 'Мои заявки', 'Заявки, где вы исполнитель'), check('ai', 'Есть предложение ИИ', 'Заявки, где предложение ассистента ждёт вашего решения'))),
        list),
      detail));
  const draw = () => {
    const q = Q.search.trim().toLowerCase();
    const rows = Q.rows.filter(t => (Q.status === 'open' ? t.status !== 'Closed' : !Q.status || t.status === Q.status) &&
      (!Q.priority || t.priority === Q.priority) && (!Q.mine || t.assignee === S.name) && (!Q.ai || t.ai.length) &&
      (!q || [t.id, t.title, t.topic, t.org].join(' ').toLowerCase().includes(q)));
    count.textContent = rows.length + ' / ' + Q.rows.length;
    list.replaceChildren(...(rows.length ? rows.slice(0, 400).map(t => {
      const [state] = slaState(t);
      return h('a', {href: '#/queue/' + t.id, class: 'item sla-' + state, role: 'listitem', 'aria-current': t.id === selected ? 'true' : false},
        h('div', {class: 'row spread'}, h('span', {class: 'row'}, prioPill(t.priority), h('small', {}, t.id + ' · ' + t.org)), slaBadge(t)),
        h('strong', {}, t.title),
        h('div', {class: 'row spread'}, h('span', {class: 'row'}, statusPill(t.status), h('small', {}, t.assignee || 'Unassigned')),
          h('span', {class: 'row'}, t.status === 'Waiting for support' && t.answered && t.last_role === 'client' ? h('span', {class: 'new-chip', tip: 'Клиент ответил или оценил решение — ход за инженером'}, 'клиент ответил') : null,
            t.ai_state && t.status === 'Waiting for support' ? h('span', {class: 'ai-chip off', tip: t.ai_state}, 'Ассистент недоступен') : null,
            t.ai.includes('A3') ? h('span', {class: 'ai-chip', tip: 'Рекомендация исполнителя ждёт решения'}, 'ИИ: исполнитель') : null,
            t.ai.includes('A4') ? h('span', {class: 'ai-chip', tip: 'Черновик ответа от ИИ ждёт вашего решения'}, 'ИИ: черновик') : null,
            t.ai.includes('A1') ? h('span', {class: 'ai-chip', tip: 'ИИ считает, что тип обращения отличается от указанного клиентом — проверьте'}, 'ИИ: другой тип') : null)));
    }) : [h('p', {class: 'blank'}, 'Нет заявок по этим условиям')]));
  };
  search.addEventListener('input', () => { Q.search = search.value; draw(); });
  status.addEventListener('change', () => { Q.status = status.value; draw(); });
  prio.addEventListener('change', () => { Q.priority = prio.value; draw(); });
  const load = async () => { Q.rows = await api('/api/tickets'); draw(); };
  await load();
  if (selected) await engineerTicket(selected, detail);
  else detail.replaceChildren(h('div', {class: 'card empty'},
    h('h2', {}, 'Выберите заявку в очереди'),
    h('p', {}, 'Карточка заявки читается сверху вниз:'),
    h('ol', {}, h('li', {}, h('b', {}, 'Обращение клиента'), ' — что написал клиент.'),
      h('li', {}, h('b', {class: 'ai-text'}, 'Предложения ИИ'), ' — тип, оценка приоритета и черновик ответа. Ничего не применяется без вас.'),
      h('li', {}, h('b', {}, 'Ваш ответ клиенту'), ' — отправка первого и следующих ответов.')),
    h('p', {class: 'muted'}, 'Справа в карточке — срок SLA, параметры, статья базы знаний и журнал действий.')));
  timer = setInterval(() => {
    if (document.hidden || busy || document.activeElement?.matches('textarea,input,select')) return;
    load().catch(() => {});
    if (selected) engineerTicket(selected, detail, true).catch(() => {});
  }, 20000);
}

const drafts = {};

async function engineerTicket(id, box, quiet) {
  let t;
  try { t = await api('/api/tickets/' + id); } catch (x) { return box.replaceChildren(h('p', {class: 'blank'}, x.message)); }
  if (quiet && box.contains(document.activeElement) && document.activeElement.matches('textarea,select')) return;
  const article = S.articles.find(a => a.topic === t.topic);
  const run = (path, body, okText) => async () => {
    if (busy) return; busy = true; box.classList.add('busy');
    try { const r = await api(`/api/tickets/${id}/${path}`, body()); toast(r.message || okText); delete drafts[id]; }
    catch (x) { toast(x.message); }
    finally { busy = false; box.classList.remove('busy'); await engineerTicket(id, box); Q.rows = await api('/api/tickets').catch(() => Q.rows); }
  };
  const a1 = t.proposals.find(p => p.kind === 'A1');
  const a2 = t.proposals.find(p => p.kind === 'A2');
  const a4 = t.proposals.find(p => p.kind === 'A4' && !p.decision);
  const a4done = t.proposals.find(p => p.kind === 'A4' && p.decision && p.decision !== 'Устарело');
  const a3 = t.proposals.find(p => p.kind === 'A3');
  const on = f => S.ai['ai.enabled'] === '1' && S.ai['ai.' + f] === '1';
  const because = p => p && p.reason ? h('p', {class: 'muted why'}, h('b', {}, 'Обоснование: '), p.reason) : null;

  // --- 2. Предложения ИИ
  const DONE = {'Принять': 'принято', 'Изменить': 'изменено', 'Отклонить': 'отклонено'};
  const decided = p => h('span', {class: 'state done' + (p.decision === 'Отклонить' ? ' rejected' : ''), tip: `Решение: ${DONE[p.decision] || p.decision}, ${p.decided_by}, ${fmt(p.decided_at)}`}, `${DONE[p.decision] || p.decision} · ${p.decided_by}`);
  const waiting = () => h('span', {class: 'state wait', tip: 'Предложение ещё не применено и ждёт вашего решения'}, 'ждёт решения');
  const ai = [];
  if (a1) {
    const typeSel = h('select', {'aria-label': 'Тип обращения'}, S.types.map(x => h('option', {selected: x === (t.type || a1.draft)}, x)));
    ai.push(h('div', {class: 'proposal'},
      h('div', {class: 'prop-head'}, h('span', {class: 'code', tip: 'А1 — тип обращения (ИИ-01)'}, 'А1'), h('b', {}, 'Тип обращения'), a1.decision ? decided(a1) : waiting()),
      h('p', {class: 'prop-value'}, a1.draft, t.type ? h('small', {}, t.type === a1.draft ? ' — совпадает с типом, который указал клиент' : ` — клиент указал «${t.type}»`) : null),
      because(a1),
      h('div', {class: 'row spread'}, meter(a1.confidence), h('small', {tip: a1.source === 'правило типов' ? 'Тип «Вопрос о версиях» определяется правилом: в обучающем наборе его нет' : 'Модель: TF-IDF и логистическая регрессия, обучена на 5282 обращениях'}, a1.source === 'правило типов' ? 'правило' : 'классификатор')),
      a1.decision ? null : h('div', {class: 'row'},
        h('button', {onclick: run('type', () => ({action: 'Принять', proposal: a1.id})), tip: 'Записать тип в заявку'}, 'Принять'),
        typeSel, h('button', {onclick: run('type', () => ({action: 'Изменить', proposal: a1.id, value: typeSel.value})), tip: 'Записать выбранный в списке тип'}, 'Изменить'),
        h('button', {class: 'danger', onclick: run('type', () => ({action: 'Отклонить', proposal: a1.id})), tip: 'Сохранить исходный тип заявки'}, 'Отклонить'))));
  }
  if (a2) {
    const rank = p => S.priorities.indexOf(p);
    const differs = a2.draft !== t.priority && a2.confidence >= 0.6;
    ai.push(h('div', {class: 'proposal'},
      h('div', {class: 'prop-head'}, h('span', {class: 'code', tip: 'А2 — проверка соответствия приоритета описанию (ИИ-02): правила приоритизации P1–P4 и классификатор оценивают приоритет по тексту; при расхождении с указанным и уверенности ≥ 0,6 — флаг и обоснование'}, 'А2'), h('b', {}, 'Приоритет по описанию'), h('span', {class: 'state info-state', tip: 'Это подсказка: приоритет меняется только после обоснования клиента (BR-14)'}, 'подсказка')),
      h('p', {class: 'prop-value'}, `${a2.draft}`, h('small', {}, ` — указан ${t.priority}`)),
      because(a2),
      differs ? h('p', {class: 'flag'}, rank(a2.draft) > rank(t.priority) ? 'Описание похоже на менее срочное обращение. Можно запросить у клиента обоснование приоритета.' : 'Описание похоже на более срочное обращение. Проверьте, не занижен ли приоритет.') : null,
      meter(a2.confidence)));
  }
  if (a3 || (on('A3') && !t.assignee && t.status !== 'Closed')) {
    const staffSel = h('select', {'aria-label': 'Исполнитель'}, S.staff.map(x => h('option', {value: x.name, selected: a3 && x.name === a3.draft}, `${x.name} · ${x.level}`)));
    ai.push(h('div', {class: 'proposal'},
      h('div', {class: 'prop-head'}, h('span', {class: 'code', tip: 'А3 — рекомендация исполнителя (ИИ-03): фильтр компетенции и уровня, затем загрузка и опыт с организацией'}, 'А3'), h('b', {}, 'Исполнитель'), a3 ? (a3.decision ? decided(a3) : waiting()) : null),
      a3 ? [h('p', {class: 'prop-value'}, a3.draft), because(a3), meter(a3.confidence),
        a3.decision ? null : h('div', {class: 'row'},
          h('button', {onclick: run('assign', () => ({action: 'Принять', proposal: a3.id})), tip: 'Назначить рекомендованного инженера (BR-06)'}, 'Назначить'),
          staffSel, h('button', {onclick: run('assign', () => ({action: 'Изменить', proposal: a3.id, value: staffSel.value, reason: prompt('Причина назначения другого инженера') || ''})), tip: 'Назначить выбранного в списке; причина обязательна (EARS-08)'}, 'Изменить'),
          h('button', {class: 'danger', onclick: run('assign', () => ({action: 'Отклонить', proposal: a3.id})), tip: 'Рекомендация не подходит — исполнителем станет первый ответивший инженер (BR-05)'}, 'Отклонить'))]
        : h('div', {class: 'stack-s'}, h('p', {}, 'Ассистент подберёт инженера с нужной компетенцией и уровнем, с учётом загрузки и опыта работы с организацией.'),
          h('button', {class: 'ai-btn', onclick: run('recommend', () => ({}), ''), tip: 'Контроллер вызовет инструменты MCP-STAFF и запишет рекомендацию; назначение — решение человека'}, 'Подобрать исполнителя'))));
  }
  let template = null;  // при выключенном черновике ИИ — шаблон статьи без вызова модели
  if (t.status === 'Waiting for support' && !on('A4') && S.ai['ai.fallback'] === '1') {
    const next = !!t.answered;
    template = h('div', {class: 'proposal template'},
      h('div', {class: 'prop-head'}, h('span', {class: 'code', tip: 'Детерминированный режим: черновик ИИ выключен администратором или мониторингом'}, 'А4'), h('b', {}, next ? 'Шаблон следующего ответа' : 'Шаблон первого ответа'), h('span', {class: 'state info-state'}, a4 ? 'ждёт решения' : 'без ИИ')),
      a4 ? h('div', {class: 'stack-s'}, h('p', {}, 'Текст статьи вставлен в поле ответа ниже. Проверьте его и отправьте.'), because(a4), h('small', {}, 'источник: ' + a4.source))
        : h('div', {class: 'stack-s'}, h('p', {}, 'Черновик ИИ выключен. Система подставит ' + (next ? 'типовое решение' : 'диагностический вопрос') + ' статьи базы знаний по категории заявки — без вызова модели.'),
          h('button', {onclick: run('suggest', () => ({}), ''), tip: 'Детерминированная логика: статья выбирается по категории заявки'}, 'Подставить шаблон статьи')));
  } else if (t.status === 'Waiting for support' && !on('A4')) {
    ai.push(h('div', {class: 'proposal'}, h('div', {class: 'prop-head'}, h('span', {class: 'code'}, 'А4'), h('b', {}, 'Черновик ответа'), h('span', {class: 'state info-state'}, 'отключён администратором')), h('p', {class: 'muted'}, 'Ответьте клиенту вручную — сроки и уведомления работают как обычно.')));
  } else if (t.status === 'Waiting for support') {
    const next = !!t.answered;
    ai.push(h('div', {class: 'proposal'},
      h('div', {class: 'prop-head'}, h('span', {class: 'code', tip: 'А4 — черновик ответа инженера (ИИ-04)'}, 'А4'), h('b', {}, next ? 'Черновик следующего ответа' : 'Черновик первого ответа'), a4 ? waiting() : null),
      a4 ? h('div', {class: 'stack-s'},
        h('p', {}, next ? 'Черновик вставлен в поле ответа ниже. Проверьте, подходит ли решение к тому, что написал клиент.' : 'Черновик вставлен в поле «Ваш ответ клиенту» ниже. Проверьте, подходит ли вопрос к проблеме клиента.'),
        because(a4),
        h('div', {class: 'row spread'}, meter(a4.confidence), h('small', {tip: article ? article.text : ''}, 'источник: ' + a4.source)))
        : h('div', {class: 'stack-s'},
          h('p', {}, next ? 'Клиент ответил. Языковая модель предложит типовое решение из статьи базы знаний или ручную диагностику.' : 'Языковая модель выберет диагностический вопрос из статьи базы знаний или предложит ручную диагностику.'),
          h('button', {class: 'ai-btn', onclick: run('suggest', () => ({}), ''), tip: 'Контроллер прочитает заявку и статью через MCP-инструменты, вызовет модель и проверит ответ. Ничего не отправляется клиенту.'}, 'Подготовить черновик'))));
  } else if (a4done) {
    ai.push(h('div', {class: 'proposal'}, h('div', {class: 'prop-head'}, h('span', {class: 'code'}, 'А4'), h('b', {}, 'Черновик первого ответа'), decided(a4done))));
  }
  const aiOff = S.ai['ai.enabled'] !== '1';
  const aiPanel = ai.length || aiOff || t.ai_state || template ? h('section', {class: 'card ai-panel'},
    h('div', {class: 'row'}, h('span', {class: 'ai-badge'}, 'ИИ'), h('span', {class: 'muted'}, 'Ассистент только предлагает — ничего не применяется без вашего решения'),
      info('Тип записывается после «Принять» или «Изменить», исполнитель — после «Назначить», ответ уходит клиенту только после вашей отправки. Предложения с уверенностью ниже порога не показываются. Вызовы инструментов и решения видны в журнале заявки.')),
    aiOff ? h('p', {class: 'flag'}, 'Ассистент отключён администратором. Заявка обрабатывается по процессу исходного процесса без предложений ИИ.') : null,
    t.ai_state ? h('p', {class: 'flag'}, t.ai_state + '. Ответьте вручную или повторите запрос; срок SLA не меняется.') : null,
    ...(aiOff ? [] : ai), template) : null;

  // --- 3. Ваш ответ клиенту
  let composer = null;
  if (t.status !== 'Closed') {
    const text = h('textarea', {'aria-label': 'Ответ клиенту', placeholder: 'Напишите ответ клиенту или подготовьте черновик ИИ выше', maxlength: 2000});
    text.value = drafts[id] ?? (a4 ? a4.draft : '');
    const origin = h('p', {class: 'origin-note'});
    const actions = h('div', {class: 'row'});
    const refresh = () => {
      const v = text.value.trim();
      text.classList.toggle('from-ai', !!a4 && v === a4.draft.trim());
      origin.replaceChildren(...(a4 ? [h('span', {class: 'ai-chip'}, v === a4.draft ? 'текст ИИ без правок' : 'текст ИИ с вашими правками'), ' Отправляя, вы принимаете решение по черновику.'] : []));
      if (a4 || !t.answered) {
        actions.replaceChildren(...(a4 ? [
          h('button', {class: 'primary', disabled: !v, onclick: run('decision', () => ({action: v === a4.draft ? 'Принять' : 'Изменить', proposal: a4.id, text: text.value})),
            tip: v === a4.draft ? 'Отправить черновик ИИ без изменений (решение «Принять»)' : 'Отправить ваш исправленный текст (решение «Изменить»)'}, v === a4.draft ? 'Принять черновик и отправить' : 'Отправить с правками'),
          h('button', {class: 'danger', onclick: run('decision', () => ({action: 'Отклонить', proposal: a4.id})), tip: 'Черновик не подходит. Заявка останется открытой, ответьте вручную.'}, 'Отклонить черновик')]
          : [h('button', {class: 'primary', disabled: !v, onclick: run('decision', () => ({action: 'Вручную', text: text.value})), tip: 'Первый ответ остановит отсчёт SLA, вы станете исполнителем, статус — «Waiting for customer»'}, 'Отправить первый ответ')]));
        if (a4 && t.answered) actions.append(h('button', {onclick: run('reply', () => ({text: text.value})), disabled: !v, tip: 'Отправить ваш текст без решения по черновику — черновик будет отмечен как устаревший'}, 'Отправить без черновика'));
      } else {
        actions.replaceChildren(...[
          h('button', {class: 'primary', disabled: !v, onclick: run('reply', () => ({text: text.value})), tip: 'Статус станет «Waiting for customer»'}, 'Отправить'),
          t.status === 'Waiting for customer' ? h('button', {disabled: !t.can_close, onclick: run('close', () => ({})),
            tip: t.can_close ? 'Закрыть: клиент не отвечает 3 рабочих дня (BR-19)' : 'Станет доступно через 3 рабочих дня без ответа клиента (BR-19)'}, 'Закрыть: нет ответа клиента') : null].filter(Boolean));
      }
    };
    text.addEventListener('input', () => { drafts[id] = text.value; refresh(); });
    refresh();
    composer = h('section', {class: 'card composer'},
      h('div', {class: 'row'}, t.answered ? h('span', {class: 'muted'}, 'Клиент увидит ответ в портале.') :
        h('ol', {class: 'steps'}, h('li', {}, 'подготовьте черновик ИИ или пишите сами'), h('li', {}, 'проверьте и поправьте текст'), h('li', {}, 'отправьте')),
        info(t.answered ? 'Ответ меняет статус на «Waiting for customer».' : 'Первый ответ фиксирует соблюдение SLA, назначает вас исполнителем (BR-05) и меняет статус на «Waiting for customer» (BR-18).')),
      text, origin, actions);
  }

  // --- имитация клиента (для показа без второго участника)
  const demo = t.status === 'Waiting for customer' ? h('section', {class: 'card demo-client'},
    h('div', {class: 'row'}, h('span', {class: 'who-tag client'}, 'Клиент'), h('b', {}, 'Ответ клиента — для показа'),
      info('Если клиента рядом нет, ответьте за него: сообщение уйдёт от имени автора заявки, статус сменится, в журнале будет запись «Имитация клиента». Текст ответа берётся из шаблона по категории заявки. Настоящий клиент отвечает в «Портале клиента».')),
    h('div', {class: 'row'},
      h('button', {onclick: run('simulate', () => ({action: 'Ответ'})), tip: 'Клиент присылает запрошенные сведения — статус «Waiting for support»'}, 'Клиент присылает сведения'),
      h('button', {onclick: run('simulate', () => ({action: 'Помогло'})), tip: 'Клиент подтверждает решение — заявка закрывается с причиной «решено» (BR-22)'}, 'Клиент: помогло'),
      h('button', {onclick: run('simulate', () => ({action: 'Не помогло'})), tip: 'Заявка возвращается инженеру (BR-21)'}, 'Клиент: не помогло'))) : null;

  // --- правая колонка
  const [state, stateText] = slaState(t);
  const span = Math.max(1, t.deadline - t.registered);
  const used = Math.min(1, Math.max(0, ((t.answered || Date.now() / 1000) - t.registered) / span));
  const bar = h('span', {class: 'progress-fill ' + state}); bar.style.width = Math.round(used * 100) + '%';
  const slaCard = h('section', {class: 'card sla-card ' + state},
    h('h2', {class: 'sec'}, 'Срок первого ответа', info('Считается от регистрации по договору SLA организации: P1–P4 = 1, 4, 8, 24 ч. За час до срока инженеры получают предупреждение, после срока — письмо о нарушении инженерам и руководителю.')),
    h('p', {class: 'sla-big'}, stateText),
    h('span', {class: 'progress', tip: 'Доля времени до срока, которая уже прошла'}, bar),
    h('small', {}, `до ${fmt(t.deadline)} · ${hoursLabel(t.org)}`));
  const row = (label, value, tip) => [h('dt', {tip}, label), h('dd', {}, value)];
  const params = section('Параметры заявки', null, h('dl', {},
    row('Исполнитель', t.assignee || 'Unassigned', 'Первый ответивший инженер становится исполнителем (BR-05)'),
    row('Тип обращения', t.type || 'не указан', 'Указывает клиент, инженер может исправить (ASM-11)'),
    row('Категория', t.topic, 'По категории выбирается статья базы знаний'),
    row('Организация', t.org, 'Организация-клиент и её договор SLA'),
    row('Автор', t.author_name, null),
    row('Зарегистрирована', fmt(t.registered), null)));
  if ((has('head') || has('engineer')) && t.status !== 'Closed') {  // BR-06, EARS-08: назначение с причиной; BR-15, EARS-09: эскалация
    const lvl = n => { const x = S.staff.find(p => p.name === n); return x ? +x.level[1] : 1; };
    const opt = list => list.map(x => h('option', {value: x.name, selected: x.name === t.assignee}, `${x.name} · ${x.level} · ${x.topics.join(', ')}`));
    const who = h('select', {'aria-label': 'Назначить исполнителя'}, opt(S.staff));
    const why = h('input', {placeholder: 'Причина: например, нет свободных, история с клиентом', 'aria-label': 'Причина назначения'});
    params.append(h('div', {class: 'stack-s assign'}, h('small', {}, 'Назначить или сменить исполнителя'), who, why,
      h('button', {onclick: run('assign', () => ({action: 'Вручную', value: who.value, reason: why.value})), tip: 'Ручное назначение (BR-06, EARS-08): в журнале — кто, когда, с кого на кого и причина'}, 'Назначить')));
    const higher = S.staff.filter(x => +x.level[1] > lvl(t.assignee));
    if (t.assignee && higher.length) {
      const up = h('select', {'aria-label': 'Эскалировать на'}, opt(higher));
      const upWhy = h('input', {placeholder: 'Причина эскалации', 'aria-label': 'Причина эскалации'});
      params.append(h('div', {class: 'stack-s assign'}, h('small', {}, 'Эскалация на инженера более высокого уровня (BR-15)'), up, upWhy,
        h('button', {onclick: run('assign', () => ({action: 'Эскалация', value: up.value, reason: upWhy.value})), tip: 'В списке только инженеры уровнем выше текущего исполнителя (EARS-09)'}, 'Эскалировать')));
    }
  }
  const ext = S.sla[t.org] && S.sla[t.org].extended;
  const extended = ext && t.status !== 'Closed' ? (() => {  // BR-17, EARS-13: расширенная поддержка
    const consent = h('textarea', {placeholder: 'Кто и когда из клиента согласовал работы с приостановкой ПО', 'aria-label': 'Согласие клиента'});
    return section('Расширенная поддержка', 'У организации расширенная поддержка: инженер может сам собрать диагностику на серверах клиента. Работы с временной приостановкой ПО — только после записи согласия клиента (BR-17).',
      h('p', {}, ext.access), consent,
      h('button', {onclick: run('remote', () => ({consent: consent.value})), tip: 'Без записанного согласия работы с приостановкой ПО не допускаются'}, 'Записать согласие клиента'));
  })() : null;
  const kb = article ? section('База знаний · ' + article.id, 'Утверждённая статья по категории заявки. Из неё ИИ берёт диагностический вопрос.', h('p', {}, article.text)) : null;
  const clientEvent = e => /^(Ответ клиента|Оценка клиента|Возобновление)/.test(e.event);
  const actorClass = a => a === 'harness' || a === 'ассистент' ? 'ai' : a === 'портал' || a === 'контроль SLA' || a === 'система' ? 'system' : 'engineer';
  const actorLabel = {ai: 'ИИ', system: 'система', engineer: 'инженер', client: 'клиент'};
  const labels = {A1: 'Тип', A2: 'Приоритет по описанию', A3: 'Исполнитель', A4: 'Черновик ответа'};
  const journal = t.proposals.map(p => {
    const fallback = p.source?.startsWith('шаблон');
    const state = p.kind === 'A2' ? 'Справочная оценка'
      : p.decision === 'Устарело' ? 'Устарело'
      : p.decision ? [DONE[p.decision] || p.decision, p.decided_by, fmt(p.decided_at)].filter(Boolean).join(' · ')
      : 'Ждёт решения';
    return h('li', {class: fallback ? 'log-system' : 'log-ai'},
      h('b', {}, p.kind + ' · ' + labels[p.kind]), h('small', {}, ' · ' + fmt(p.created)),
      h('div', {}, p.draft), h('div', {class: 'detail'}, [p.source, p.confidence != null
        ? 'уверенность ' + p.confidence.toFixed(2).replace('.', ',') : null, p.reason].filter(Boolean).join(' · ')),
      h('strong', {}, state));
  });
  const wasOpen = box.querySelector('.log-card[open]')?.dataset.ticket === t.id;
  const log = h('details', {class: 'card log-card', open: wasOpen, 'data-ticket': t.id},
    h('summary', {tip: 'Предложения, вызовы инструментов и решения по этой заявке'}, h('b', {}, 'Журнал заявки')),
    journal.length ? h('div', {}, h('h3', {}, 'Предложения и решения'), h('ul', {class: 'log'}, journal)) : null,
    h('h3', {}, 'События заявки'),
    h('ul', {class: 'log'}, t.log.map(e => { const c = clientEvent(e) ? 'client' : actorClass(e.actor); return h('li', {class: 'log-' + c},
      h('div', {class: 'row'}, h('span', {class: 'who-tag ' + c}, actorLabel[c]), h('b', {}, e.event)),
      h('small', {}, new Date(e.at).toLocaleString('ru-RU', {timeZone: tz()}) + ' · ' + e.actor), e.detail ? h('div', {class: 'detail'}, e.detail) : null); })));

  box.replaceChildren(
    h('header', {class: 'ticket-head'},
      h('div', {class: 'row'}, h('span', {class: 'eyebrow'}, 'Заявка ' + t.id), prioPill(t.priority), statusPill(t.status), t.close_reason ? h('span', {class: 'pill', tip: 'Причина закрытия'}, t.close_reason) : null),
      h('h1', {}, t.title), stepper(t.status)),
    h('div', {class: 'cols'},
      h('div', {class: 'stack'},
        h('div', {class: 'zone'}, h('span', {class: 'zone-num'}, '1'), h('h2', {class: 'zone-title'}, 'Обращение клиента')),
        clientMessage(t), thread(t.messages, true),
        aiPanel ? h('div', {class: 'zone'}, h('span', {class: 'zone-num ai'}, '2'), h('h2', {class: 'zone-title'}, 'Предложения ИИ')) : null, aiPanel,
        composer ? h('div', {class: 'zone'}, h('span', {class: 'zone-num'}, aiPanel ? '3' : '2'), h('h2', {class: 'zone-title'}, t.answered ? 'Ваш ответ клиенту' : 'Ваш первый ответ клиенту')) : null, composer, demo),
      h('div', {class: 'stack'}, slaCard, params, extended, kb, log)));
}

// ---------------------------------------------------------------- отчёты
async function reportsView() {
  const today = new Date().toLocaleDateString('sv-SE', {timeZone: tz()});
  const monthAgo = new Date(Date.now() - 30 * 86400000).toLocaleDateString('sv-SE', {timeZone: tz()});
  const from = h('input', {type: 'date', value: monthAgo, 'aria-label': 'С'});
  const to = h('input', {type: 'date', value: today, 'aria-label': 'По'});
  const out = h('div', {class: 'stack'});
  $('view').replaceChildren(
    pageHead('Отчёты и показатели', 'Отчёты из исходного процесса, показатели SLA и качество ИИ-ассистента за выбранный период регистрации заявок.',
      h('div', {class: 'row'}, h('small', {}, 'Период'), from, to)), out);
  const load = async () => {
    const r = await api(`/api/reports?from=${from.value}&to=${to.value}`);
    const k = r.kpi, pct = v => v == null ? '—' : String(v).replace('.', ',') + ' %';
    const tile = (value, label, tip) => h('div', {class: 'card tile', tip, tabindex: 0}, h('b', {}, value), h('span', {}, label));
    const bars = rows => { const max = Math.max(1, ...rows.map(x => x[1])); return h('table', {}, h('tr', {}, h('th', {}, 'Значение'), h('th', {}, 'Заявок'), h('th', {}, '')),
      rows.map(([name, n]) => h('tr', {}, h('td', {}, name), h('td', {}, n), h('td', {class: 'barcell'}, barEl(n / max))))); };
    const cls = S.classifier;
    out.replaceChildren(
      h('div', {class: 'tiles'},
        tile(k.tickets, 'заявок за период', 'Сколько заявок зарегистрировано в выбранный период'),
        tile(pct(k.sla_share), 'первых ответов в срок · KPI-01', 'Доля заявок с первым ответом до срока среди тех, где ответ дан или срок уже истёк. Цель — не менее 95 %.'),
        tile(pct(k.median_share), 'время ответа от норматива · KPI-02', 'Медиана: какую долю нормативного срока занял первый ответ. Цель — не более 50 %.'),
        tile(k.breaches, 'нарушений срока', 'Заявки, по которым истёк срок первого ответа (ушло письмо о нарушении)'),
        tile(k.open, 'открытых заявок', 'Заявки не в статусе Closed')),
      h('div', {class: 'grid2'},
        section('Заявки по типам обращений', 'Отчёт ФТ-27: количество заявок за период в разрезе типов.', bars(r.by_type)),
        section('Заявки по приоритетам', 'Отчёт ФТ-29: количество заявок за период в разрезе приоритетов.', bars(r.by_priority))),
      section('Сотрудники клиентов с неудовлетворёнными заявками', 'Отчёт ФТ-28: авторы заявок за период, которые не закрыты с причиной «решено» (ASM-09).',
        r.unsatisfied.length ? h('table', {}, h('tr', {}, h('th', {}, 'Сотрудник'), h('th', {}, 'Организация'), h('th', {}, 'Заявки')),
          r.unsatisfied.slice(0, 50).map(([name, org, ids]) => h('tr', {}, h('td', {}, name), h('td', {}, org), h('td', {}, ids.length > 6 ? ids.slice(0, 6).join(', ') + ` и ещё ${ids.length - 6}` : ids.join(', '))))) : h('p', {class: 'blank'}, 'Нет')),
      h('div', {class: 'grid2'},
        section('Решения по предложениям ИИ', 'Сколько предложений ассистента инженеры приняли без правок, изменили или отклонили (ИИ-10).', h('table', {},
          h('tr', {}, h('th', {}, 'Предложение'), h('th', {}, 'Принято'), h('th', {}, 'Изменено'), h('th', {}, 'Отклонено')),
          h('tr', {}, h('td', {}, 'А4 · черновик ответа'), h('td', {}, k.drafts['Принять']), h('td', {}, k.drafts['Изменить']), h('td', {}, k.drafts['Отклонить'])),
          h('tr', {}, h('td', {}, 'А1 · тип обращения'), h('td', {}, k.types['Принять']), h('td', {}, k.types['Изменить']), h('td', {}, k.types['Отклонить'])))),
        cls ? section('Качество классификатора', 'Проверка на 1321 отложенном обращении. «Базовая» — точность, если всегда отвечать самым частым классом.',
          h('table', {}, h('tr', {}, h('th', {}, 'Задача'), h('th', {}, 'Accuracy'), h('th', {}, 'Macro-F1'), h('th', {}, 'Базовая')),
            h('tr', {}, h('td', {}, 'А1 · тип'), h('td', {}, cls.metrics.type.accuracy), h('td', {}, cls.metrics.type.macro_f1), h('td', {}, cls.metrics.type.baseline_majority)),
            h('tr', {}, h('td', {}, 'А2 · приоритет'), h('td', {}, cls.metrics.priority.accuracy), h('td', {}, cls.metrics.priority.macro_f1), h('td', {}, cls.metrics.priority.baseline_majority))),
          h('small', {}, 'Цель ИИ-01: accuracy ≥ 0,85 и macro-F1 ≥ 0,80. Данные синтетические, оценка оптимистична.')) : null));
  };
  from.addEventListener('change', load); to.addEventListener('change', load);
  await load();
}

function barEl(share) { const b = h('div', {class: 'bar'}); b.style.width = Math.round(share * 100) + '%'; return b; }

// ---------------------------------------------------------------- уведомления
const KIND_TIP = {
  'Новая заявка': 'BR-12: о новой заявке — отдельное письмо каждому инженеру и сообщение в канал Slack.',
  'Обновление заявки': 'BR-12: клиент ответил — письмо исполнителю (или всем инженерам, если исполнителя нет).',
  'Смена статуса': 'BR-12: смена статуса — сообщение в канал Slack.',
  'Предупреждение SLA': 'BR-11: за час до срока первого ответа — письмо всем инженерам (ASM-10).',
  'Нарушение SLA': 'BR-10: срок первого ответа истёк — письмо всем инженерам и руководителю.',
  'Заявка зарегистрирована': 'Письмо клиенту: номер заявки и срок первого ответа.',
  'Ответ инженера': 'Письмо клиенту: инженер ответил в заявке, ответ виден в портале.',
  'Заявка закрыта': 'Письмо клиенту: заявка закрыта без ответа клиента (BR-19), её можно возобновить 2 недели.',
};
const FOR_CLIENT = ['Заявка зарегистрирована', 'Ответ инженера', 'Заявка закрыта'];

async function notificationsView() {
  const chan = h('select', {'aria-label': 'Канал'}, [['', 'Все каналы'], ['email', 'Почта'], ['slack', 'Slack']].map(([v, l]) => h('option', {value: v}, l)));
  const who = h('select', {'aria-label': 'Кому'}, [['', 'Все адресаты'], ['staff', 'Сотрудникам поддержки'], ['client', 'Клиентам']].map(([v, l]) => h('option', {value: v}, l)));
  const list = h('div', {class: 'card'});
  $('view').replaceChildren(
    pageHead('Журнал уведомлений', 'Письма и сообщения Slack, которые система отправила по правилам исходного процесса: инженерам и руководителю — о заявках и сроках, клиентам — о регистрации, ответе и закрытии. В демонстрационном сервисе они не уходят наружу.', h('div', {class: 'row'}, chan, who)),
    list);
  const load = async () => {
    const all = await api('/api/notifications' + (chan.value ? '?channel=' + chan.value : ''));
    const rows = all.filter(n => !who.value || (who.value === 'client') === FOR_CLIENT.includes(n.kind));
    list.replaceChildren(...(rows.length ? rows.map(n => h('div', {class: 'note' + (FOR_CLIENT.includes(n.kind) ? ' to-client' : '')},
      h('span', {class: 'chan ' + n.channel, tip: n.channel === 'email' ? 'Корпоративная почта: отдельное письмо с деталями' : 'Канал #support в корпоративном Slack'}, n.channel === 'email' ? 'Письмо' : 'Slack'),
      h('div', {}, h('div', {class: 'row spread'}, h('b', {tip: KIND_TIP[n.kind] || ''}, n.kind + ' · ', (n.ticket ? h('a', {href: '#/queue/' + n.ticket}, n.ticket) : 'ассистент')), h('small', {}, fmt(n.at))),
        h('small', {}, (FOR_CLIENT.includes(n.kind) ? 'Клиенту: ' : 'Кому: ') + n.recipients), h('p', {}, n.text)))) : [h('p', {class: 'blank'}, 'Уведомлений пока нет. Они появятся, когда клиент создаст заявку или подойдёт срок.')]));
  };
  chan.addEventListener('change', load); who.addEventListener('change', load);
  await load();
  timer = setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 20000);
}

// ---------------------------------------------------------------- ИИ-ассистент: выключатели и мониторинг
async function aiView() {
  const box = h('div', {class: 'stack'});
  $('view').replaceChildren(pageHead('ИИ-ассистент', 'Выключатели ассистента и функций, порог уверенности и бюджет (меняет администратор), мониторинг по неделям: доля принятых предложений, задержка и стоимость черновика, распределение типов.'), box);
  const r = await api('/api/ai');
  const set = r.settings, admin = has('admin'), inputs = {};
  const sw = (key, label, tip) => { const b = h('input', {type: 'checkbox', checked: set[key] === '1', disabled: !admin}); inputs[key] = () => b.checked ? '1' : '0'; return h('label', {class: 'check', tip}, b, label); };
  const num = (key, label, tip) => { const i = h('input', {type: 'number', step: 'any', min: 0, value: set[key], disabled: !admin, class: 'num'}); inputs[key] = () => i.value; return h('label', {class: 'field', tip}, h('span', {class: 'label'}, label), i); };
  const save = h('button', {class: 'primary', disabled: !admin, onclick: async () => {
    const body = {}; for (const [k, f] of Object.entries(inputs)) if (f() !== set[k]) body[k] = f();
    try { toast((await api('/api/ai', body)).message); S = await api('/api/session'); aiView(); } catch (x) { toast(x.message); }
  }}, 'Сохранить');
  const pct = v => v == null ? '—' : Math.round(v * 100) + ' %';
  const num2 = v => v == null ? '—' : String(v).replace('.', ',');
  const period = w => fmt(w.from, {hour: undefined, minute: undefined}) + ' – ' + fmt(w.to, {hour: undefined, minute: undefined});
  box.replaceChildren(
    section('Управление', 'ИИ-08: администратор выключает ассистента целиком или отдельные функции; заявки при этом обрабатываются по процессу исходного процесса. ИИ-10, ИИ-12: функция отключается сама, если доля принятых предложений ниже порога две недели подряд, стоимость обработки заявки выше бюджета или обнаружен дрейф данных; черновик тогда готовится по шаблону статьи.',
      h('div', {class: 'row'}, sw('ai.enabled', 'Ассистент включён', 'Выключатель ассистента целиком'),
        sw('ai.A1', 'А1 · тип', 'Тип обращения'), sw('ai.A2', 'А2 · приоритет', 'Несоответствие приоритета'),
        sw('ai.A3', 'А3 · исполнитель', 'Рекомендация исполнителя'), sw('ai.A4', 'А4 · черновик', 'Черновик ответа'),
        sw('ai.fallback', 'Шаблон без ИИ', 'Если черновик ИИ выключен, система подставляет вопрос или решение статьи без вызова модели')),
      h('div', {class: 'grid-num'},
        num('ai.threshold', 'Порог уверенности', 'Предложения с уверенностью ниже порога не показываются (ИИ-08)'),
        num('ai.accept_min.A1', 'Мин. доля принятых А1', 'ИИ-10'), num('ai.accept_min.A3', 'Мин. доля принятых А3', 'ИИ-10'),
        num('ai.accept_min.A4', 'Мин. доля принятых А4', 'ИИ-04, ИИ-10'), num('ai.min_decisions', 'Мин. решений в неделю', 'Меньше решений — неделя не учитывается'),
        num('ai.cost_per_hour', 'Стоимость сервера модели, ₽/ч', 'Для расчёта стоимости черновика (ИИ-12)'), num('ai.budget_per_ticket', 'Бюджет на заявку, ₽', 'ИИ-12'),
        num('ai.drift_min', 'Мин. заявок для дрейфа', 'PSI считается, если за неделю не меньше стольких новых заявок'),
        num('ai.psi_max', 'Порог дрейфа, PSI', 'PSI типов или категорий за неделю не ниже порога — функция отключается (0,25 — общепринятая граница дрейфа)')),
      admin ? save : h('small', {}, 'Изменять настройки может администратор.')),
    section('Мониторинг по неделям', 'ИИ-10: доля принятых предложений (принято без правок или с правками) по функциям, задержка и стоимость черновика, типы обращений для контроля дрейфа.',
      h('table', {}, h('tr', {}, ['Неделя', 'А1 · принято', 'А3 · принято', 'А4 · принято / без правок', 'А4 · время, медиана / 95 %', 'Токенов', '₽ на заявку', 'Дрейф, PSI типов / категорий', 'Типы обращений'].map(x => h('th', {}, x))),
        r.weeks.map(w => h('tr', {},
          h('td', {}, period(w)),
          h('td', {}, `${pct(w.A1.accepted)} (${w.A1.decisions})`),
          h('td', {}, `${pct(w.A3.accepted)} (${w.A3.decisions})`),
          h('td', {}, `${pct(w.A4.accepted)} / ${pct(w.A4.as_is)} (${w.A4.decisions})`),
          h('td', {}, `${num2(w.A4.median_s)} / ${num2(w.A4.p95_s)} с`),
          h('td', {}, w.A4.tokens ?? '—'),
          h('td', {}, num2(w.A4.cost_per_ticket)),
          h('td', {class: (w.drift.psi_type ?? 0) >= +set['ai.psi_max'] || (w.drift.psi_topic ?? 0) >= +set['ai.psi_max'] ? 'warn' : ''}, `${num2(w.drift.psi_type)} / ${num2(w.drift.psi_topic)}`),
          h('td', {}, Object.entries(w.types).map(([k, v]) => `${k}: ${v}`).join('; ') || '—'))))),
    await observeSection(num2));
}

async function observeSection(num2) {
  // наблюдаемость — SLI за последний час, вызовы модели и последние операции трасс.
  const o = await api('/api/observe').catch(() => null);
  if (!o) return h('div');
  const ms = v => v == null ? '—' : Math.round(v * 1000) + ' мс';
  const routes = Object.entries(o.routes).sort((a, b) => b[1].requests - a[1].requests).slice(0, 10);
  return section('Наблюдаемость', 'SLI сервиса за последний час: доступность, задержка по маршрутам, ошибки; вызовы модели, токены и стоимость; последние операции трасс (запрос → инструменты MCP → модель). Метрики для Prometheus — /metrics, журнал — logs/app.jsonl.',
    h('div', {class: 'grid-num'},
      h('div', {class: 'kpi'}, h('b', {}, o.availability == null ? '—' : (o.availability * 100).toFixed(2).replace('.', ',') + ' %'), h('small', {}, 'доступность (без ответов 5xx)')),
      h('div', {class: 'kpi'}, h('b', {}, String(o.requests)), h('small', {}, `запросов, ошибок 5xx: ${o.errors_5xx}`)),
      h('div', {class: 'kpi'}, h('b', {}, String(o.llm.calls)), h('small', {}, `вызовов модели, сбоев: ${o.llm.failed}`)),
      h('div', {class: 'kpi'}, h('b', {}, num2(o.llm.cost_rub) + ' ₽'), h('small', {}, `стоимость вызовов, токенов: ${o.llm.tokens}`))),
    h('table', {}, h('tr', {}, ['Маршрут', 'Запросов', 'p50', 'p95', '5xx'].map(x => h('th', {}, x))),
      routes.map(([r, v]) => h('tr', {}, h('td', {}, r), h('td', {}, String(v.requests)), h('td', {}, ms(v.p50)), h('td', {}, ms(v.p95)), h('td', {}, String(v.errors))))),
    h('h4', {}, 'Последние операции трасс'),
    h('table', {}, h('tr', {}, ['Время', 'Трасса', 'Операция', 'Заявка', 'Длительность', 'Итог'].map(x => h('th', {}, x))),
      o.spans.slice(-12).reverse().map(x => h('tr', {}, h('td', {}, fmt(x.at)), h('td', {}, h('code', {}, x.trace || '—')),
        h('td', {}, x.name + (x.tool ? ' · ' + x.tool : '') + (x.model ? ' · ' + x.model : '')), h('td', {}, x.ticket || '—'), h('td', {}, ms(x.seconds)), h('td', {}, x.status)))));
}
