/* Dalila widget: one custom element in a closed shadow root, no dependency, no build step.
   Embed: <script src=".../widget.js" data-key="dlw_..." data-api="..." data-lang="fr" data-zone="12" defer></script>
   Page API: window.Dalila.setContext({zone, lot, language}). All dynamic text goes through textContent. */
(function () {
  "use strict";

  if (window.Dalila) return; // a second load is harmless

  var VERSION = "1";
  var TAG = "dalila-widget";
  var LANGUAGES = ["fr", "ar", "en"];
  var MAX_QUESTION = 1000;
  var TIMEOUT_MS = 15000;
  var HOST_Z_INDEX = "2147483000";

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
    },
  };

  var CSS = [
    ":host{all:initial;display:block;}",
    "*{box-sizing:border-box;}",
    ".dw-root{font:14px/1.45 system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;color:#1b2330;}",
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
  function has(object, name) {
    return Object.prototype.hasOwnProperty.call(object, name);
  }

  var context = { zone: null, lot: null, language: "fr" };
  var initialLanguage = script ? script.getAttribute("data-lang") : null;
  if (isLanguage(initialLanguage)) context.language = initialLanguage;
  var initialZone = script ? Number(script.getAttribute("data-zone")) : NaN;
  if (isId(initialZone)) context.zone = initialZone;

  var ui = null; // set when the element is built
  var wantOpen = false;

  function setContext(next) {
    if (!next || typeof next !== "object") return;
    if (has(next, "zone") && (next.zone === null || isId(next.zone))) context.zone = next.zone;
    if (has(next, "lot") && (next.lot === null || isId(next.lot))) context.lot = next.lot;
    if (has(next, "language") && isLanguage(next.language)) {
      context.language = next.language;
      if (ui) ui.applyLanguage();
    }
  }
  function getContext() {
    return { zone: context.zone, lot: context.lot, language: context.language };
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

    header.appendChild(title);
    header.appendChild(close);
    form.appendChild(input);
    form.appendChild(send);
    panel.appendChild(header);
    panel.appendChild(messages);
    panel.appendChild(error);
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
    function setBusy(value) {
      busy = value;
      send.disabled = value;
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
      var body = JSON.stringify({
        question: question,
        context: { zone_code: context.zone, lot_id: context.lot, language: context.language },
      });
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
