// The function below is INJECTED into a logged-in linkedin.com tab via
// chrome.scripting.executeScript. Because it is serialized and re-parsed in the
// page, it must be fully self-contained: it may only use things that exist in
// the page (fetch, document, crypto, URL, JSON) plus its own arguments. It must
// NOT reference `chrome`, imports, or any variable from this module's scope.
//
// ===========================================================================
//  >>> IF SOMETHING STOPS WORKING, THE ENDPOINT SHAPES BELOW ARE WHY. <<<
//  LinkedIn's internal "Voyager" API is private and unversioned; they rotate
//  paths, query ids and payloads without notice. To retune: open linkedin.com,
//  DevTools -> Network -> filter "voyager", do the action by hand, copy the
//  request URL/headers/body, and update the matching branch here.
//  Confidence notes per endpoint: [stable-ish] vs [fragile].
// ===========================================================================

export function injectedVoyager(method, params) {
  const BASE = 'https://www.linkedin.com/voyager/api';

  function csrfToken() {
    // JSESSIONID looks like: "ajax:1234567890". The csrf-token header wants the
    // value without the surrounding quotes.
    const m = document.cookie.match(/JSESSIONID="?([^";]+)"?/);
    return m ? m[1] : null;
  }

  function headers(extra) {
    const token = csrfToken();
    const h = {
      'accept': 'application/vnd.linkedin.normalized+json+2.1',
      'csrf-token': token || '',
      'x-restli-protocol-version': '2.0.0',
      'x-li-lang': 'en_US',
    };
    return Object.assign(h, extra || {});
  }

  async function getJson(url, extraHeaders) {
    const res = await fetch(url, {
      method: 'GET',
      headers: headers(extraHeaders),
      credentials: 'include',
    });
    const text = await res.text();
    let json = null;
    try { json = text ? JSON.parse(text) : null; } catch { /* leave as text */ }
    const signal = classify(res, text);
    if (!res.ok || signal) {
      return { ok: false, error: `HTTP ${res.status}`, status: res.status, signal, body: json || text.slice(0, 400) };
    }
    return { ok: true, json };
  }

  async function postJson(url, body, extraHeaders) {
    const res = await fetch(url, {
      method: 'POST',
      headers: headers(Object.assign({ 'content-type': 'application/json; charset=UTF-8' }, extraHeaders || {})),
      credentials: 'include',
      body: JSON.stringify(body),
    });
    const text = await res.text();
    let json = null;
    try { json = text ? JSON.parse(text) : null; } catch { /* ignore */ }
    const signal = classify(res, text);
    if (!res.ok || signal) {
      return { ok: false, error: `HTTP ${res.status}`, status: res.status, signal, body: json || text.slice(0, 400) };
    }
    return { ok: true, json };
  }

  const enc = encodeURIComponent;

  // Classify a failed/suspicious response so the bridge's circuit breaker can
  // stop everything when LinkedIn pushes back.
  //   429, 999   -> 'ratelimited'
  //   401/403, or a redirect to an auth-wall/checkpoint/challenge -> 'challenge'
  function classify(res, text) {
    const url = res.url || '';
    if (res.status === 429 || res.status === 999) return 'ratelimited';
    if (res.status === 401 || res.status === 403) return 'challenge';
    if (/\/(authwall|checkpoint|challenge|uas\/login)/i.test(url)) return 'challenge';
    // 200 but the body is a login HTML page (session expired mid-flight).
    if (res.ok && typeof text === 'string' && /<html/i.test(text) && /login|checkpoint/i.test(text)) {
      return 'challenge';
    }
    return null;
  }

  // --- request routing -----------------------------------------------------
  async function run() {
    if (!csrfToken()) {
      return { ok: false, error: 'No JSESSIONID cookie found. Are you logged in to linkedin.com in this browser?' };
    }

    switch (method) {
      // [stable-ish] the signed-in member
      case 'get_me':
        return wrap(await getJson(`${BASE}/me`));

      // [stable-ish] legacy profileView returns positions/education/etc.
      case 'get_profile': {
        const id = enc(params.publicId);
        return wrap(await getJson(`${BASE}/identity/profiles/${id}/profileView`));
      }

      // [fragile] blended search; result shape lives in `included`.
      case 'search_people': {
        const q =
          `${BASE}/search/blended` +
          `?keywords=${enc(params.keywords)}` +
          `&origin=GLOBAL_SEARCH_HEADER&q=all` +
          `&filters=List(resultType-%3EPEOPLE)` +
          `&count=${params.count}&start=0`;
        return wrap(await getJson(q), { hint: 'people search shape is in json.included[]' });
      }

      // [fragile] jobs search. If this returns empty, capture the current
      // request from DevTools (Network -> "voyager" while searching jobs).
      case 'search_jobs': {
        const filters = params.remote
          ? '&filters=List(workplaceType-%3E2)' // 2 = Remote (may change)
          : '';
        const loc = params.location ? `&location=${enc(params.location)}` : '';
        const q =
          `${BASE}/search/hits` +
          `?keywords=${enc(params.keywords)}` +
          `&origin=JOB_SEARCH_PAGE_QUERY_EXPANSION&q=jserpFilters` +
          `${loc}${filters}` +
          `&count=${params.count}&start=0`;
        return wrap(await getJson(q), { hint: 'job hits are in json.included[]; see README to retune' });
      }

      // [stable-ish]
      case 'get_job': {
        const id = enc(params.jobId);
        return wrap(await getJson(`${BASE}/jobs/jobPostings/${id}`));
      }

      // [fragile] classic messaging inbox
      case 'list_conversations': {
        const q = `${BASE}/messaging/conversations?keyVersion=LEGACY_INBOX&count=${params.count}`;
        return wrap(await getJson(q), { hint: 'threads in json.elements[]; ids look like "2-..."' });
      }

      // [fragile] events in one thread
      case 'get_conversation': {
        const id = enc(params.conversationId);
        const q = `${BASE}/messaging/conversations/${id}/events?count=${params.count}`;
        return wrap(await getJson(q));
      }

      // [fragile][WRITE] send into an existing thread
      case 'send_message': {
        const id = enc(params.conversationId);
        const url = `${BASE}/messaging/conversations/${id}/events?action=create`;
        const body = {
          eventCreate: {
            originToken: (crypto.randomUUID ? crypto.randomUUID() : String(Date.now())),
            value: {
              'com.linkedin.voyager.messaging.create.MessageCreate': {
                body: params.text,
                attachments: [],
                attributedBody: { text: params.text, attributes: [] },
                mediaAttachments: [],
              },
            },
          },
          dedupeByClientGeneratedToken: false,
        };
        const r = await postJson(url, body);
        if (!r.ok) return r;
        return { ok: true, sent: true, conversationId: params.conversationId };
      }

      default:
        return { ok: false, error: `unknown method: ${method}` };
    }
  }

  // Attach the raw json plus any hint, without ever throwing on shape.
  function wrap(result, extra) {
    if (!result.ok) return result;
    const out = { ok: true, data: result.json };
    if (extra) Object.assign(out, extra);
    return out;
  }

  return run();
}
