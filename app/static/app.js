const tg = window.Telegram?.WebApp;
const $ = (selector) => document.querySelector(selector);
let plans = [];
let session = null;
let toastTimer;

if (tg) {
  tg.ready();
  tg.expand();
  tg.setHeaderColor?.('#080b16');
  tg.setBackgroundColor?.('#080b16');
}

function toast(message, isError = false) {
  const el = $('#toast');
  el.textContent = message;
  el.style.borderColor = isError ? 'rgba(255,110,130,.4)' : '';
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 3500);
}

async function api(path, body = {}) {
  const response = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({...body, init_data: tg?.initData || ''})
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || 'Не удалось выполнить запрос');
  return data;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
}

function renderPlans() {
  $('#plans-grid').innerHTML = plans.map(plan => `
    <article class="plan-card ${plan.popular ? 'popular' : ''}">
      ${plan.popular ? '<span class="popular-label">ВЫБИРАЮТ ЧАЩЕ</span>' : ''}
      <div class="plan-name">${escapeHtml(plan.title)}</div>
      <div class="plan-days">${plan.days} дней доступа</div>
      <div class="plan-price"><b>${plan.stars}</b><span>★</span></div>
      <ul><li>Безлимитный трафик</li><li>Один личный ключ</li><li>${plan.days === 365 ? 'Максимальная выгода' : 'Без автопродления'}</li></ul>
      <button class="button ${plan.popular ? 'button-primary' : 'button-ghost'}" data-buy="${plan.code}">Выбрать ${escapeHtml(plan.title)} <span>↗</span></button>
    </article>`).join('');
  document.querySelectorAll('[data-buy]').forEach(button => button.addEventListener('click', () => buy(button)));
}

function statusLabel(status) {
  return ({fulfilled:'Выполнен', paid:'Оплачен', processing:'Выдача', failed:'Ожидает выдачи', created:'Не оплачен', cancelled:'Отменён'})[status] || status;
}

function renderCabinet() {
  const container = $('#cabinet-content');
  if (!session) return;
  const sub = session.subscription;
  const name = escapeHtml(session.user.first_name || 'Пользователь');
  const expiry = sub.expires_at ? new Date(sub.expires_at).toLocaleString('ru-RU', {day:'2-digit',month:'long',year:'numeric'}) : '—';
  const orders = session.orders.filter(o => o.status !== 'created' && o.status !== 'cancelled');
  container.innerHTML = `<div class="cabinet-dashboard">
    <div class="subscription-card">
      <div class="user-row"><div><h3>Привет, ${name}</h3><small>Личный кабинет AID VPN</small></div><span class="status ${sub.active ? 'active' : ''}">${sub.active ? 'АКТИВНА' : 'НЕАКТИВНА'}</span></div>
      ${sub.subscription_url ? `<div class="sub-label">ПОДПИСКА ДЕЙСТВУЕТ ДО</div><div class="expiry">${expiry}</div><div class="sub-label" style="margin-bottom:8px">ТВОЯ ССЫЛКА-ПОДПИСКА</div><div class="key-field"><code>${escapeHtml(sub.subscription_url)}</code><button class="copy-button" id="copy-key">Копировать</button></div><p style="font-size:9px;color:#727b91;margin:12px 0 0">Не передавай ссылку другим — это твой личный ключ.</p>` : `<div class="no-subscription">У тебя пока нет активной подписки.<br>Выбери тариф выше — ключ появится здесь после оплаты.</div><a class="button button-primary" href="#plans">Выбрать тариф ↗</a>`}
    </div>
    <div class="order-history"><h3>История операций</h3>${orders.length ? orders.slice(0,6).map(order => `<div class="order"><div><b>${order.days} дней · ${order.stars} ★</b><small>${escapeHtml(order.id)} · ${new Date(order.created_at).toLocaleDateString('ru-RU')}</small></div><span class="order-status">${statusLabel(order.status)}</span></div>`).join('') : '<p style="font-size:11px;color:#929aaf">Здесь появятся твои покупки.</p>'}<button class="button button-ghost" id="refresh" style="width:100%;min-height:40px;margin-top:18px;font-size:11px">Обновить данные</button></div>
  </div>`;
  $('#copy-key')?.addEventListener('click', copyKey);
  $('#refresh')?.addEventListener('click', loadSession);
}

async function copyKey() {
  const key = session?.subscription?.subscription_url;
  if (!key) return;
  try {
    await navigator.clipboard.writeText(key);
  } catch {
    const area = document.createElement('textarea');
    area.value = key; document.body.appendChild(area); area.select();
    document.execCommand('copy'); area.remove();
  }
  toast('Ключ скопирован');
}

async function buy(button) {
  if (!tg?.initData) {
    toast('Покупка доступна внутри Telegram. Открой AID VPN через бота.', true);
    $('#cabinet').scrollIntoView({behavior:'smooth'});
    return;
  }
  const old = button.innerHTML;
  button.disabled = true; button.textContent = 'Создаём счёт…';
  try {
    const result = await api('/api/buy', {plan: button.dataset.buy});
    if (tg.openInvoice) {
      tg.openInvoice(result.invoice_url, async status => {
        if (status === 'paid') {
          toast('Оплата принята. Выдаём ключ…');
          setTimeout(loadSession, 1800);
          setTimeout(loadSession, 5000);
          $('#cabinet').scrollIntoView({behavior:'smooth'});
        } else if (status === 'failed') toast('Оплата не прошла. Попробуй ещё раз.', true);
      });
    } else {
      window.open(result.invoice_url, '_blank');
    }
  } catch (error) { toast(error.message, true); }
  finally { button.disabled = false; button.innerHTML = old; }
}

async function loadSession() {
  if (!tg?.initData) return;
  try {
    session = await api('/api/session');
    renderCabinet();
  } catch (error) { toast(error.message, true); }
}

async function init() {
  $('#year').textContent = new Date().getFullYear();
  try {
    const config = await fetch('/api/config').then(r => r.json());
    plans = config.plans; renderPlans();
    if (config.bot_username) $('#open-bot').href = `https://t.me/${config.bot_username}`;
    const support = `https://t.me/${config.support_username}`;
    $('#support-link').href = support; $('#footer-support').href = support;
  } catch { $('#plans-grid').innerHTML = '<div class="loading-card">Не удалось загрузить тарифы. Обновите страницу.</div>'; }
  if (tg?.initData) {
    $('#open-bot')?.remove();
    await loadSession();
  }
  document.querySelectorAll('.mobile-nav a').forEach(link => link.addEventListener('click', () => {
    document.querySelectorAll('.mobile-nav a').forEach(x => x.classList.remove('active'));
    link.classList.add('active');
  }));
}

init();
