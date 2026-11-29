/* Dalila widget: one custom element in a closed shadow root, no dependency, no build step.
   Embed: <script src=".../widget.js" data-key="dlw_..." data-api="..." data-lang="fr" data-zone="12" defer></script>
   Page API: window.Dalila.setContext({zone, lot, language}). All dynamic text goes through textContent.
   The conversation id and the voice consent live in script variables only: nothing is written to storage. */
(function () {
  "use strict";

  if (window.Dalila) return; // a second load is harmless

  var VERSION = "1";
  var TAG = "dalila-widget";
  var LANGUAGES = ["fr", "ar", "en"];
  var MAX_QUESTION = 1000;
  var TIMEOUT_MS = 15000;
  var HOST_Z_INDEX = "2147483000";
  var SPOKEN_TIMEOUT_MS = 30000;
  var VOICE_NOTICE_VERSION = "v1";
  var VOICE_RATE = 16000;
  var VOICE_MAX_SECONDS = 30;
  var CONVERSATION_ID = /^[0-9a-f]{32}$/;
  var AUDIO_MIME = /^audio\/[A-Za-z0-9.+-]+$/;
  var BASE64 = /^[A-Za-z0-9+\/]+={0,2}$/;

  var LABELS = {
    fr: {
      launcher: "Poser une question",
      title: "Dalila",
      placeholder: "Votre question",
      send: "Envoyer",
      close: "Fermer",
      provisional: "Réponse provisoire",
      sources: "Sources",
      errorGeneric: "Une erreur est survenue. Veuillez réessayer.",
      errorRate: "Trop de questions, réessayez dans quelques instants.",
      errorLong: "La question est trop longue (1000 caractères au maximum).",
      mic: "Parler (maintenir appuyé)",
      consent: "Votre voix est envoyée au serveur de l'AFI pour être transcrite, sans être conservée. Vous pouvez continuer à écrire sans accepter.",
      accept: "Accepter",
      decline: "Refuser",
      errorVoice: "La voix n'est pas disponible pour le moment. Vous pouvez écrire votre question.",
      voiceUnavailable: "La voix n'est pas disponible pour le moment ; écrivez votre question.",
      micHint: "Maintenez le bouton pour parler",
    },
    ar: {
      launcher: "اطرح سؤالاً",
      title: "دليلة",
      placeholder: "سؤالك",
      send: "إرسال",
      close: "إغلاق",
      provisional: "إجابة مؤقتة",
      sources: "المصادر",
      errorGeneric: "حدث خطأ. يرجى المحاولة مرة أخرى.",
      errorRate: "عدد كبير من الأسئلة، حاول مجدداً بعد قليل.",
      errorLong: "السؤال طويل جداً (1000 حرف كحد أقصى).",
      mic: "تحدّث (اضغط مطولاً)",
      consent: "يُرسل صوتك إلى خادم الوكالة لتحويله إلى نص دون حفظه. يمكنك متابعة الكتابة دون الموافقة.",
      accept: "أوافق",
      decline: "أرفض",
      errorVoice: "الصوت غير متاح حالياً. يمكنك كتابة سؤالك.",
      voiceUnavailable: "الصوت غير متاح حالياً؛ اكتب سؤالك.",
      micHint: "اضغط مطولاً على الزر للتحدث",
    },
    en: {
      launcher: "Ask a question",
      title: "Dalila",
      placeholder: "Your question",
      send: "Send",
      close: "Close",
      provisional: "Provisional answer",
      sources: "Sources",
      errorGeneric: "Something went wrong. Please try again.",
      errorRate: "Too many questions, please retry shortly.",
      errorLong: "The question is too long (1000 characters at most).",
      mic: "Speak (hold to talk)",
      consent: "Your voice is sent to AFI's server to be transcribed, and is not kept. You can keep typing without accepting.",
      accept: "Accept",
      decline: "Decline",
      errorVoice: "Voice is not available right now. You can type your question.",
      voiceUnavailable: "Voice is not available right now; please type your question.",
      micHint: "Hold the button to speak",
    },
  };

  var CSS = [
    ":host{all:initial;display:block;}",
    "*{box-sizing:border-box;}",
    ".dw-root{all:initial;display:block;font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;font-size:14px;font-style:normal;font-weight:400;line-height:1.45;letter-spacing:normal;word-spacing:normal;text-transform:none;text-align:start;white-space:normal;color:#1b2330;direction:ltr;}",
    ".dw-root[dir='rtl']{direction:rtl;}",
    ".dw-hint{padding:0 10px;color:#4a5565;font-size:13px;}",
    ".dw-hint:empty{display:none;}",
    ".dw-launcher{display:block;margin:0;padding:10px 16px;border:0;border-radius:24px;background:#0f5f4a;color:#fff;font:inherit;font-weight:600;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.25);}",
    ".dw-launcher:focus-visible,.dw-send:focus-visible,.dw-close:focus-visible,.dw-followup:focus-visible{outline:2px solid #f5a623;outline-offset:2px;}",
    ".dw-panel{display:flex;flex-direction:column;width:340px;max-width:calc(100vw - 32px);height:460px;max-height:calc(100vh - 96px);margin-bottom:8px;background:#fff;border:1px solid #cfd6df;border-radius:12px;box-shadow:0 6px 24px rgba(0,0,0,.25);overflow:hidden;}",
    ".dw-panel[data-open='false']{display:none;}",
    ".dw-header{display:flex;align-items:center;justify-content:space-between;padding:10px 12px;background:#0f5f4a;color:#fff;}",
    ".dw-title{font-weight:700;}",
    ".dw-close{border:0;background:transparent;color:#fff;font:inherit;cursor:pointer;}",
    ".dw-messages{flex:1;overflow-y:auto;padding:10px;display:flex;flex-direction:column;gap:8px;}",
    ".dw-message{max-width:90%;padding:8px 10px;border-radius:10px;background:#eef1f5;overflow-wrap:anywhere;}",
    ".dw-message.dw-user{align-self:flex-end;background:#d9efe7;}",
    ".dw-badge{display:inline-block;margin-top:6px;padding:1px 8px;border-radius:10px;background:#fff1d6;color:#6b4500;font-size:12px;}",
    ".dw-sources{margin-top:6px;font-size:12px;color:#4a5565;}",
    ".dw-source{display:block;}",
    ".dw-followups{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;}",
    ".dw-followup{padding:4px 10px;border:1px solid #0f5f4a;border-radius:14px;background:#fff;color:#0f5f4a;font:inherit;font-size:12px;cursor:pointer;}",
    ".dw-error{padding:0 10px;color:#a4161a;font-size:13px;}",
    ".dw-error:empty{display:none;}",
    ".dw-form{display:flex;gap:6px;padding:10px;border-top:1px solid #cfd6df;}",
    ".dw-input{flex:1;min-width:0;padding:8px;border:1px solid #9aa5b4;border-radius:8px;font:inherit;color:inherit;background:#fff;}",
    ".dw-send{padding:8px 12px;border:0;border-radius:8px;background:#0f5f4a;color:#fff;font:inherit;cursor:pointer;}",
    ".dw-send:disabled{opacity:.5;cursor:default;}",
    ".dw-citations{margin-top:6px;font-size:12px;color:#4a5565;}",
    ".dw-citation{display:block;margin-top:4px;}",
    ".dw-citation-title{font-weight:600;}",
    ".dw-citation-excerpt{display:block;font-style:italic;}",
    ".dw-citation a{color:#0f5f4a;}",
    ".dw-mic{padding:8px 10px;border:1px solid #0f5f4a;border-radius:8px;background:#fff;color:#0f5f4a;font:inherit;cursor:pointer;}",
    ".dw-mic[data-recording='true']{background:#a4161a;border-color:#a4161a;color:#fff;}",
    ".dw-mic:disabled{opacity:.5;cursor:default;}",
    ".dw-mic:focus-visible,.dw-consent-accept:focus-visible,.dw-consent-decline:focus-visible{outline:2px solid #f5a623;outline-offset:2px;}",
    ".dw-consent{display:flex;flex-direction:column;gap:6px;padding:8px 10px;border-top:1px solid #cfd6df;background:#f7f9fb;font-size:13px;}",
    ".dw-consent[data-open='false']{display:none;}",
    ".dw-consent-actions{display:flex;gap:6px;}",
    ".dw-consent-accept,.dw-consent-decline{padding:4px 10px;border:1px solid #0f5f4a;border-radius:8px;background:#fff;color:#0f5f4a;font:inherit;cursor:pointer;}",
    ".dw-consent-accept{background:#0f5f4a;color:#fff;}",
  ].join("");

  var script = document.currentScript;
  var apiBase = script ? (script.getAttribute("data-api") || "").trim().replace(/\/+$/, "") : "";
  var siteKey = script ? (script.getAttribute("data-key") || "").trim() : "";

  function isId(value) {
    return typeof value === "number" && isFinite(value) && Math.floor(value) === value && value > 0;
  }
  function isLanguage(value) {
    return LANGUAGES.indexOf(value) !== -1;
  }
  function makeDeviceId() {
    var out = "";
    var bytes = null;
    try {
      if (typeof crypto !== "undefined" && crypto.getRandomValues) bytes = crypto.getRandomValues(new Uint8Array(16));
    } catch (failure) {
      bytes = null;
    }
    for (var i = 0; i < 16; i++) {
      var value = bytes ? bytes[i] : Math.floor(Math.random() * 256);
      out += (value < 16 ? "0" : "") + value.toString(16);
    }
    return out;
  }
  function voiceSupported() {
    return (
      typeof navigator !== "undefined" &&
      !!navigator.mediaDevices &&
      typeof navigator.mediaDevices.getUserMedia === "function" &&
      typeof AudioContext !== "undefined"
    );
  }
  function has(object, name) {
    return Object.prototype.hasOwnProperty.call(object, name);
  }

  var context = { zone: null, zoneName: null, lot: null, language: "fr" };
  function zoneName(value) {
    if (typeof value !== "string") return null;
    var trimmed = value.trim();
    return trimmed.length >= 1 && trimmed.length <= 100 ? trimmed : null;
  }
  var initialLanguage = script ? script.getAttribute("data-lang") : null;
  if (isLanguage(initialLanguage)) context.language = initialLanguage;
  var initialZone = script ? Number(script.getAttribute("data-zone")) : NaN;
  if (isId(initialZone)) context.zone = initialZone;
  else if (script && zoneName(script.getAttribute("data-zone"))) context.zoneName = zoneName(script.getAttribute("data-zone"));

  var conversationId = null; // the id the server returned; script memory only, never storage
  var voiceConsent = false; // for this page load only
  var deviceId = makeDeviceId(); // 32 random hex characters, kept in memory

  var ui = null; // set when the element is built
  var wantOpen = false;

  function setContext(next) {
    if (!next || typeof next !== "object") return;
    if (has(next, "zone")) {
      // a zone id, or a zone name the server resolves (« Zone synthétique A », « zone A »); null clears both
      if (next.zone === null || isId(next.zone)) {
        context.zone = next.zone;
        context.zoneName = null;
      } else if (zoneName(next.zone)) {
        context.zone = null;
        context.zoneName = zoneName(next.zone);
      }
    }
    if (has(next, "lot") && (next.lot === null || isId(next.lot))) context.lot = next.lot;
    if (has(next, "language") && isLanguage(next.language)) {
      context.language = next.language;
      if (ui) ui.applyLanguage();
    }
  }
  function getContext() {
    return { zone: context.zone !== null ? context.zone : context.zoneName, lot: context.lot, language: context.language };
  }
  function setOpen(open) {
    wantOpen = open;
    if (ui) ui.applyOpen();
  }

  window.Dalila = {
    setContext: setContext,
    getContext: getContext,
    open: function () {
      setOpen(true);
    },
    close: function () {
      setOpen(false);
    },
    version: VERSION,
  };

  if (!apiBase || !siteKey) {
    console.warn("Dalila widget: data-key and data-api are required; nothing was rendered.");
    return;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.setAttribute("class", className);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function sourceText(source) {
    var text;
    if (source.kind === "aggregate") {
      text = source.table + " [" + source.filter + "]: " + source.count;
    } else {
      text = source.table + "." + source.column + " = " + source.row;
    }
    if (typeof source.data_version === "string" && source.data_version) {
      text += " (" + source.data_version + ")";
    }
    return text;
  }

  // Box-filter downsample to 16 kHz, then a 16-bit mono PCM WAV (same header as web/lib/voice-wav.ts).
  function toWav(chunks, inputRate) {
    var total = 0;
    var i;
    var j;
    for (i = 0; i < chunks.length; i++) total += chunks[i].length;
    var input = new Float32Array(total);
    var offset = 0;
    for (i = 0; i < chunks.length; i++) {
      input.set(chunks[i], offset);
      offset += chunks[i].length;
    }
    var ratio = inputRate > VOICE_RATE ? inputRate / VOICE_RATE : 1;
    var length = Math.min(Math.floor(input.length / ratio), VOICE_MAX_SECONDS * VOICE_RATE);
    if (length <= 0) return null;
    var buffer = new ArrayBuffer(44 + length * 2);
    var view = new DataView(buffer);
    function text(at, value) {
      for (var k = 0; k < value.length; k++) view.setUint8(at + k, value.charCodeAt(k));
    }
    text(0, "RIFF");
    view.setUint32(4, 36 + length * 2, true);
    text(8, "WAVE");
    text(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, VOICE_RATE, true);
    view.setUint32(28, VOICE_RATE * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    text(36, "data");
    view.setUint32(40, length * 2, true);
    for (i = 0; i < length; i++) {
      var start = Math.floor(i * ratio);
      var end = Math.min(input.length, Math.floor((i + 1) * ratio));
      var sum = 0;
      for (j = start; j < end; j++) sum += input[j];
      var sample = end > start ? sum / (end - start) : 0;
      sample = Math.max(-1, Math.min(1, sample));
      view.setInt16(44 + i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    }
    return buffer;
  }

  function safeUrl(value) {
    return typeof value === "string" && /^https?:\/\//i.test(value) ? value : null;
  }

  function build(host) {
    var busy = false;
    var labelled = []; // [element, label key, attribute name or null for text]

    function label(key) {
      return LABELS[context.language][key];
    }
    function bind(node, key, attribute) {
      labelled.push([node, key, attribute]);
      if (attribute) node.setAttribute(attribute, label(key));
      else node.textContent = label(key);
    }

    // The host element keeps these properties even if the page styles it. Longhands only: a browser
    // may normalize a shorthand, which would make the observer rewrite it forever.
    function pin() {
      var rtl = context.language === "ar";
      var wanted = [
        ["display", "block"],
        ["position", "fixed"],
        ["z-index", HOST_Z_INDEX],
        ["top", "auto"],
        ["right", rtl ? "auto" : "16px"],
        ["bottom", "16px"],
        ["left", rtl ? "16px" : "auto"],
        ["width", "auto"],
        ["height", "auto"],
        ["visibility", "visible"],
        ["letter-spacing", "normal"],
        ["word-spacing", "normal"],
        ["text-transform", "none"],
        ["white-space", "normal"],
        ["text-align", "start"],
      ];
      for (var i = 0; i < wanted.length; i++) {
        var name = wanted[i][0];
        var value = wanted[i][1];
        if (host.style.getPropertyValue(name) !== value || host.style.getPropertyPriority(name) !== "important") {
          host.style.setProperty(name, value, "important");
        }
      }
    }

    var root = host.attachShadow({ mode: "closed" });
    var style = el("style");
    style.textContent = CSS;
    root.appendChild(style);

    var wrap = el("div", "dw-root");
    var launcher = el("button", "dw-launcher");
    launcher.setAttribute("type", "button");
    var panel = el("div", "dw-panel");
    var header = el("div", "dw-header");
    var title = el("span", "dw-title");
    var close = el("button", "dw-close");
    close.setAttribute("type", "button");
    var messages = el("div", "dw-messages");
    messages.setAttribute("aria-live", "polite");
    var error = el("div", "dw-error");
    error.setAttribute("role", "alert");
    var hint = el("div", "dw-hint");
    hint.setAttribute("role", "status");
    var form = el("form", "dw-form");
    var input = el("input", "dw-input");
    input.setAttribute("type", "text");
    input.setAttribute("maxlength", String(MAX_QUESTION));
    var send = el("button", "dw-send");
    send.setAttribute("type", "submit");

    bind(launcher, "launcher", null);
    bind(launcher, "launcher", "aria-label");
    bind(title, "title", null);
    bind(close, "close", null);
    bind(close, "close", "aria-label");
    bind(input, "placeholder", "placeholder");
    bind(input, "placeholder", "aria-label");
    bind(send, "send", null);

    // Push to talk, only where the browser can record. The text input never depends on it.
    var mic = null;
    var consent = null;
    var accept = null;
    var decline = null;
    if (voiceSupported()) {
      mic = el("button", "dw-mic", "\uD83C\uDF99");
      mic.setAttribute("type", "button");
      mic.setAttribute("data-recording", "false");
      bind(mic, "mic", "aria-label");
      bind(mic, "mic", "title");
      consent = el("div", "dw-consent");
      consent.setAttribute("data-open", "false");
      consent.setAttribute("role", "dialog");
      var consentText = el("div", "dw-consent-text");
      bind(consentText, "consent", null);
      var consentActions = el("div", "dw-consent-actions");
      accept = el("button", "dw-consent-accept");
      accept.setAttribute("type", "button");
      bind(accept, "accept", null);
      decline = el("button", "dw-consent-decline");
      decline.setAttribute("type", "button");
      bind(decline, "decline", null);
      consentActions.appendChild(accept);
      consentActions.appendChild(decline);
      consent.appendChild(consentText);
      consent.appendChild(consentActions);
    }

    header.appendChild(title);
    header.appendChild(close);
    form.appendChild(input);
    if (mic) form.appendChild(mic);
    form.appendChild(send);
    panel.appendChild(header);
    panel.appendChild(messages);
    panel.appendChild(error);
    panel.appendChild(hint);
    if (consent) panel.appendChild(consent);
    panel.appendChild(form);
    wrap.appendChild(panel);
    wrap.appendChild(launcher);
    root.appendChild(wrap);

    function applyLanguage() {
      var dir = context.language === "ar" ? "rtl" : "ltr";
      for (var i = 0; i < labelled.length; i++) {
        var entry = labelled[i];
        if (entry[2]) entry[0].setAttribute(entry[2], label(entry[1]));
        else entry[0].textContent = label(entry[1]);
      }
      wrap.setAttribute("dir", dir);
      panel.setAttribute("dir", dir);
      panel.setAttribute("lang", context.language);
      launcher.setAttribute("dir", dir);
      launcher.setAttribute("lang", context.language);
      pin();
    }
    function applyOpen() {
      panel.setAttribute("data-open", wantOpen ? "true" : "false");
      launcher.setAttribute("aria-expanded", wantOpen ? "true" : "false");
    }

    function showError(key) {
      error.textContent = key ? label(key) : "";
    }
    function showHint(key) {
      hint.textContent = key ? label(key) : "";
    }
    function setBusy(value) {
      busy = value;
      send.disabled = value;
      if (mic) mic.disabled = value;
    }
    function addMessage(role) {
      var message = el("div", "dw-message dw-" + role);
      messages.appendChild(message);
      return message;
    }
    function scrollDown() {
      messages.scrollTop = messages.scrollHeight;
    }

    function renderAnswer(data) {
      if (!data || typeof data.text !== "string") throw new Error("shape");
      if (typeof data.conversation_id === "string" && CONVERSATION_ID.test(data.conversation_id)) {
        conversationId = data.conversation_id;
      }
      var message = addMessage("bot");
      message.appendChild(el("div", "dw-text", data.text));
      if (data.provisional === true) {
        var badge = el("span", "dw-badge");
        bind(badge, "provisional", null);
        message.appendChild(badge);
      }
      var sources = Array.isArray(data.sources) ? data.sources : [];
      if (sources.length > 0) {
        var box = el("div", "dw-sources");
        var heading = el("div", "dw-sources-title");
        bind(heading, "sources", null);
        box.appendChild(heading);
        for (var i = 0; i < sources.length; i++) {
          if (sources[i] && typeof sources[i] === "object") {
            box.appendChild(el("span", "dw-source", sourceText(sources[i])));
          }
        }
        message.appendChild(box);
      }
      var citations = Array.isArray(data.citations) ? data.citations : [];
      var shown = citations.filter(function (c) {
        return c && typeof c === "object" && typeof c.title === "string";
      });
      if (shown.length > 0) {
        var cites = el("div", "dw-citations");
        var citeHeading = el("div", "dw-citations-title");
        bind(citeHeading, "sources", null);
        cites.appendChild(citeHeading);
        shown.forEach(function (c) {
          var item = el("div", "dw-citation");
          var url = safeUrl(c.url);
          if (url) {
            var link = el("a", "dw-citation-title", c.title);
            link.setAttribute("href", url);
            link.setAttribute("target", "_blank");
            link.setAttribute("rel", "noopener noreferrer");
            item.appendChild(link);
          } else {
            item.appendChild(el("span", "dw-citation-title", c.title));
          }
          if (typeof c.excerpt === "string" && c.excerpt) item.appendChild(el("span", "dw-citation-excerpt", c.excerpt));
          cites.appendChild(item);
        });
        message.appendChild(cites);
      }
      var followUps = Array.isArray(data.follow_ups) ? data.follow_ups : [];
      if (followUps.length > 0) {
        var row = el("div", "dw-followups");
        followUps.forEach(function (item) {
          if (!item || typeof item.label !== "string" || typeof item.question !== "string") return;
          var button = el("button", "dw-followup", item.label);
          button.setAttribute("type", "button");
          button.addEventListener("click", function () {
            ask(item.question);
          });
          row.appendChild(button);
        });
        message.appendChild(row);
      }
      scrollDown();
    }

    function ask(raw) {
      var question = String(raw).trim();
      if (!question || busy) return;
      showError(null);
      if (question.length > MAX_QUESTION) {
        showError("errorLong");
        return;
      }
      addMessage("user").textContent = question;
      input.value = "";
      scrollDown();
      setBusy(true);
      var controller = new AbortController();
      var timer = setTimeout(function () {
        controller.abort();
      }, TIMEOUT_MS);
      var payload = {
        question: question,
        context: { zone_code: context.zone, lot_id: context.lot, language: context.language },
      };
      if (context.zoneName) payload.context.zone_name = context.zoneName;
      if (conversationId) payload.conversation_id = conversationId;
      var body = JSON.stringify(payload);
      new Promise(function (resolve) {
        resolve(
          fetch(apiBase + "/dalila/widget/ask", {
            method: "POST",
            credentials: "omit",
            headers: { "content-type": "application/json", "x-dalila-key": siteKey },
            body: body,
            signal: controller.signal,
          }),
        );
      })
        .then(function (response) {
          clearTimeout(timer);
          if (response.status === 429) throw new Error("rate");
          if (!response.ok) throw new Error("http");
          return response.json();
        })
        .then(renderAnswer)
        .catch(function (failure) {
          clearTimeout(timer);
          showError(failure && failure.message === "rate" ? "errorRate" : "errorGeneric");
        })
        .then(function () {
          setBusy(false);
        });
    }

    // ---- voice -------------------------------------------------------------------------------------------------
    var held = false; // the visitor is still pressing the button
    var recorder = null; // { stream, audio, node, chunks, timer }

    function releaseRecorder() {
      var current = recorder;
      recorder = null;
      if (!current) return null;
      if (current.timer !== null) clearTimeout(current.timer);
      try {
        current.node.disconnect();
      } catch (failure) {
        /* already disconnected */
      }
      current.stream.getTracks().forEach(function (track) {
        track.stop();
      });
      try {
        var closing = current.audio.close();
        if (closing && closing.catch) closing.catch(function () {});
      } catch (failure) {
        /* already closed */
      }
      return current;
    }

    function startRecording() {
      held = true;
      mic.setAttribute("data-recording", "true");
      showError(null);
      showHint(null);
      new Promise(function (resolve) {
        resolve(navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }));
      })
        .then(function (stream) {
          var audio = new AudioContext();
          var source = audio.createMediaStreamSource(stream);
          var node = audio.createScriptProcessor(4096, 1, 1);
          var current = { stream: stream, audio: audio, node: node, chunks: [], rate: audio.sampleRate, timer: null };
          node.onaudioprocess = function (event) {
            current.chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
          };
          source.connect(node);
          node.connect(audio.destination);
          current.timer = setTimeout(stopRecording, VOICE_MAX_SECONDS * 1000);
          recorder = current;
          if (!held) stopRecording(); // released before the microphone opened
        })
        .catch(function (failure) {
          held = false;
          mic.setAttribute("data-recording", "false");
          var name = failure && failure.name;
          var missing =
            typeof navigator === "undefined" ||
            !navigator.mediaDevices ||
            name === "NotFoundError" ||
            name === "NotAllowedError" ||
            name === "NotReadableError";
          showError(missing ? "voiceUnavailable" : "errorVoice");
        });
    }

    function stopRecording() {
      held = false;
      mic.setAttribute("data-recording", "false");
      var current = releaseRecorder();
      if (!current) return;
      var clip = toWav(current.chunks, current.rate);
      if (clip) sendSpoken(clip);
    }

    function sendSpoken(clip) {
      if (busy) return;
      showError(null);
      setBusy(true);
      var controller = new AbortController();
      var timer = setTimeout(function () {
        controller.abort();
      }, SPOKEN_TIMEOUT_MS);
      var query = "?lang=" + encodeURIComponent(context.language);
      if (conversationId) query += "&conversation_id=" + encodeURIComponent(conversationId);
      new Promise(function (resolve) {
        resolve(
          fetch(apiBase + "/dalila/widget/spoken" + query, {
            method: "POST",
            credentials: "omit",
            headers: {
              "content-type": "audio/wav",
              "x-dalila-key": siteKey,
              "x-voice-consent": VOICE_NOTICE_VERSION,
              "x-device-id": deviceId,
            },
            body: clip,
            signal: controller.signal,
          }),
        );
      })
        .then(function (response) {
          clearTimeout(timer);
          if (response.status === 429) throw new Error("rate");
          if (response.status === 503) throw new Error("unavailable");
          if (!response.ok) throw new Error("voice");
          return response.json();
        })
        .then(function (data) {
          if (!data || typeof data.heard !== "string" || !data.heard.trim()) throw new Error("voice");
          if (!data.answer || typeof data.answer.text !== "string") throw new Error("voice");
          addMessage("user").textContent = data.heard;
          renderAnswer(data.answer);
          play(data);
        })
        .catch(function (failure) {
          clearTimeout(timer);
          var reason = failure && failure.message;
          showError(reason === "rate" ? "errorRate" : reason === "unavailable" ? "voiceUnavailable" : "errorVoice");
        })
        .then(function () {
          setBusy(false);
        });
    }

    function play(data) {
      if (typeof data.audio_b64 !== "string" || typeof data.audio_mime !== "string") return;
      if (!BASE64.test(data.audio_b64) || !AUDIO_MIME.test(data.audio_mime)) return;
      try {
        var playing = new Audio("data:" + data.audio_mime + ";base64," + data.audio_b64).play();
        if (playing && playing.catch) playing.catch(function () {});
      } catch (failure) {
        /* the written answer is already shown */
      }
    }

    function press() {
      if (busy || held) return;
      if (!voiceConsent) {
        consent.setAttribute("data-open", "true"); // nothing is recorded before the visitor accepts
        return;
      }
      startRecording();
    }
    function releasePress() {
      if (held) stopRecording();
    }

    if (mic) {
      mic.addEventListener("pointerdown", function (event) {
        if (event && event.preventDefault) event.preventDefault();
        press();
      });
      mic.addEventListener("pointerup", releasePress);
      mic.addEventListener("pointerleave", releasePress);
      mic.addEventListener("pointercancel", releasePress);
      mic.addEventListener("keydown", function (event) {
        if (event && (event.key === " " || event.key === "Enter")) {
          if (event.preventDefault) event.preventDefault();
          if (!event.repeat) press();
        }
      });
      mic.addEventListener("keyup", function (event) {
        if (event && (event.key === " " || event.key === "Enter")) releasePress();
      });
      accept.addEventListener("click", function () {
        voiceConsent = true;
        consent.setAttribute("data-open", "false");
        showHint("micHint");
      });
      decline.addEventListener("click", function () {
        consent.setAttribute("data-open", "false");
      });
    }

    launcher.addEventListener("click", function () {
      setOpen(!wantOpen);
    });
    close.addEventListener("click", function () {
      setOpen(false);
    });
    panel.addEventListener("keydown", function (event) {
      if (event && event.key === "Escape") setOpen(false);
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      ask(input.value);
    });

    ui = { applyLanguage: applyLanguage, applyOpen: applyOpen };
    applyLanguage();
    applyOpen();
    new MutationObserver(pin).observe(host, { attributes: true, attributeFilter: ["style"] });
  }

  if (!customElements.get(TAG)) {
    customElements.define(
      TAG,
      class extends HTMLElement {
        connectedCallback() {
          if (!ui) build(this);
        }
      },
    );
  }

  function mount() {
    document.body.appendChild(document.createElement(TAG));
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
