// Popup UI: reflects bridge connection + arm state, lets the user arm sending
// (the human-in-the-loop gate) and edit connection settings.

const $ = (id) => document.getElementById(id);
let countdownTimer = null;

function send(cmd, extra) {
  return new Promise((resolve) => chrome.runtime.sendMessage({ cmd, ...extra }, resolve));
}

function fmtRemaining(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, '0')}`;
}

async function refresh() {
  const st = await send('getState');
  if (!st) return;

  $('dot').className = 'dot ' + (st.connected ? 'ok' : 'bad');
  $('connText').textContent = st.connected ? 'connected to bridge' : 'disconnected';
  $('endpoint').textContent = `${st.host}:${st.port}`;
  $('host').value = st.host;
  $('port').value = st.port;

  const armed = st.armed;
  $('armState').textContent = armed ? 'ARMED' : 'read-only';
  $('armState').style.color = armed ? '#2e7d32' : '';
  $('armBtn').disabled = armed;
  $('disarmBtn').disabled = !armed;

  if (countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
  if (armed) {
    const tick = () => {
      const left = st.armedUntil - Date.now();
      if (left <= 0) { $('countdown').textContent = ''; refresh(); return; }
      $('countdown').textContent = `armed for ${fmtRemaining(left)}`;
    };
    tick();
    countdownTimer = setInterval(tick, 1000);
  } else {
    $('countdown').textContent = '';
  }
}

$('armBtn').addEventListener('click', async () => { await send('arm', { minutes: 5 }); refresh(); });
$('disarmBtn').addEventListener('click', async () => { await send('disarm'); refresh(); });
$('saveBtn').addEventListener('click', async () => {
  await send('saveSettings', { host: $('host').value.trim(), port: $('port').value.trim(), token: $('token').value });
  setTimeout(refresh, 600);
});

refresh();
