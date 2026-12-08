// Settings page: readiness dashboard, one card per activity, provider and
// model management, local model installs. No framework and no CDN: every
// change is a small fetch against the Flask server.
(function () {
  var S = null;            // full /api/settings payload
  var chain = [];          // fallback model ids, in order
  var sttChain = [];       // API fallback entries for listening
  var ttsChain = [];       // API fallback entries for speaking
  var dirty = false;
  var CUSTOM = "__custom__";

  function el(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function api(path, opts) {
    return fetch(path, opts).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, j: j }; },
        function () { return { ok: r.ok, j: {} }; });
    });
  }
  function postJSON(path, body) {
    return api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    });
  }
  function byId(list, id) {
    for (var i = 0; i < (list || []).length; i++) {
      if (list[i].id === id) return list[i];
    }
    return null;
  }
  function findModel(id) { return byId(S.config.models, id); }
  function findProvider(id) { return byId(S.config.providers, id); }
  function capsOf(p) { return (p && p.capabilities) || ["chat"]; }
  function capLabel(id) {
    var c = byId(S.capabilities, id);
    return c ? c.label : id;
  }
  function isGoogle(p) {
    return /generativelanguage\.googleapis\.com/.test((p && p.base_url) || "");
  }

  // ---- small UI helpers ---------------------------------------------------
  function setChip(node, level, text) {
    if (!node) return;
    node.className = "chip " + (level || "");
    node.textContent = text;
  }
  function levelText(level) {
    return level === "ready" ? "آماده" : level === "warn" ? "با احتیاط" : "ناقص";
  }
  function setSaveState(text, level) {
    var node = el("save-state");
    node.textContent = text;
    node.className = "muted save-" + (level || "idle");
  }
  function markDirty() {
    dirty = true;
    setSaveState("تغییرات ذخیره‌نشده", "warn");
  }
  function toast(text) { setSaveState(text, "good"); }

  function modeOf(name) {
    var r = document.querySelector('input[name="' + name + '"]:checked');
    return r ? r.value : "local";
  }
  function setRadio(name, value) {
    var r = document.querySelector('input[name="' + name + '"][value="' + value + '"]');
    if (r) r.checked = true;
  }
  function applyModePanels() {
    ["listen", "speak"].forEach(function (stage) {
      var m = modeOf(stage + "-mode");
      // Both audio cards share one shape: the API fields show for «API» and
      // «خودکار», the local panel only for «لوکال». In «خودکار» the chain's
      // last row is the local engine (and, for speaking, its voice picker),
      // so the card stays as compact as the listening one.
      var showApi = m !== "local";
      var showLocal = m === "local";
      var nodes = document.querySelectorAll('[data-panel="' + stage + '-local"]');
      for (var i = 0; i < nodes.length; i++) nodes[i].classList.toggle("hidden", !showLocal);
      nodes = document.querySelectorAll('[data-panel="' + stage + '-api"]');
      for (var j = 0; j < nodes.length; j++) nodes[j].classList.toggle("hidden", !showApi);
      var hint = el(stage + "-auto-hint");
      if (hint) hint.classList.toggle("hidden", m !== "auto");
      // A fallback chain only exists for «خودکار»; in «لوکال» and «API» there
      // is nothing to order, so the section stays out of the way.
      var chainBox = document.querySelector('[data-chain-section="' + stage + '"]');
      if (chainBox) chainBox.classList.toggle("hidden", m !== "auto");
    });
  }

  // ---- readiness ----------------------------------------------------------
  function renderReadiness() {
    var r = S.readiness || {};
    var grid = el("readiness");
    grid.innerHTML = "";
    ["listen", "brain", "speak"].forEach(function (key) {
      var item = r[key] || {};
      var card = document.createElement("div");
      card.className = "ready-card " + (item.level || "error");
      card.innerHTML =
        "<div class='ready-top'><strong>" + esc(item.label || key) + "</strong>" +
        "<span class='badge'>" +
        (item.mode === "api" ? "API" : item.mode === "auto" ? "خودکار" : "لوکال") +
        "</span></div>" +
        "<p>" + esc(item.detail || "") + "</p>";
      var btn = document.createElement("button");
      btn.className = "small";
      btn.textContent = "تنظیم";
      btn.onclick = function () {
        var target = el("act-" + key);
        if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
      };
      card.appendChild(btn);
      grid.appendChild(card);
      setChip(el(key + "-chip"), item.level, levelText(item.level));
    });
    setChip(
      el("overall-chip"),
      r.all_ready ? "ready" : "error",
      r.all_ready ? "همه‌چیز آماده است" : "یک یا چند مرحله ناقص است"
    );
    el("activity-hint").textContent = r.needs_local_install
      ? "چون مرحله‌ای روی لوکال است، مدلش را از بخش «مدل‌های لوکال» نصب کن یا همان مرحله را روی API بگذار."
      : "";
  }

  // ---- activity cards -----------------------------------------------------
  function providerSelect(id, capability, current) {
    var sel = el(id);
    var usable = (S.config.providers || []).filter(function (p) {
      return capsOf(p).indexOf(capability) >= 0;
    });
    var html = "<option value=''>— انتخاب کن —</option>";
    usable.forEach(function (p) {
      html += "<option value='" + esc(p.id) + "'" + (p.id === current ? " selected" : "") +
        ">" + esc(p.name) + "</option>";
    });
    if (current && !byId(usable, current)) {
      var p = findProvider(current);
      if (p) {
        html += "<option value='" + esc(p.id) + "' selected>" + esc(p.name) +
          " — قابلیت " + esc(capLabel(capability)) + " ندارد</option>";
      }
    }
    sel.innerHTML = html;
    var hint = el(id.split("-")[0] + "-hint");
    if (hint) {
      hint.textContent = usable.length
        ? ""
        : "هیچ ارائه‌دهنده‌ای قابلیت «" + capLabel(capability) +
          "» ندارد؛ از بخش ارائه‌دهنده‌ها یکی اضافه کن (مثلاً OpenAI یا Groq).";
    }
  }

  function fillDatalist(id, values) {
    var list = el(id);
    if (!list) return;
    list.innerHTML = (values || []).map(function (v) {
      return "<option value=\"" + esc(v) + "\"></option>";
    }).join("");
  }

  // Model picker: a select that the server fills live, plus a "custom" entry
  // so a model the provider did not list can still be typed.
  function fillModelSelect(selectId, customId, values, current) {
    var sel = el(selectId);
    var custom = el(customId);
    values = (values || []).slice();
    if (current && values.indexOf(current) < 0) values.unshift(current);
    var html = "<option value=\"\">— انتخاب کن —</option>";
    values.forEach(function (v) {
      html += "<option value=\"" + esc(v) + "\"" + (v === current ? " selected" : "") +
        ">" + esc(v) + "</option>";
    });
    html += "<option value=\"" + CUSTOM + "\">— مدل دلخواه (دستی) —</option>";
    sel.innerHTML = html;
    if (current) {
      sel.value = current;
      custom.value = current;
    }
    custom.classList.add("hidden");
  }

  function modelValue(selectId, customId) {
    var sel = el(selectId);
    if (!sel) return "";
    if (sel.value === CUSTOM) {
      var custom = el(customId);
      return custom ? custom.value.trim() : "";
    }
    return sel.value || "";
  }

  function bindCustomToggle(selectId, customId) {
    var sel = el(selectId);
    var custom = el(customId);
    sel.addEventListener("change", function () {
      var manual = sel.value === CUSTOM;
      custom.classList.toggle("hidden", !manual);
      if (manual) custom.focus();
      markDirty();
    });
  }

  function loadModels(pid, capability, selectId, customId, stateId, keep, done) {
    var state = el(stateId);
    var provider = findProvider(pid);
    var before = keep || "";
    if (!pid) {
      fillModelSelect(selectId, customId, [], "");
      if (state) state.textContent = "ارائه‌دهنده انتخاب نشده";
      return;
    }
    if (state) state.textContent = "…در حال گرفتن فهرست از " + (provider ? provider.name : pid);

    api("/api/providers/" + encodeURIComponent(pid) + "/models?capability=" + capability)
      .then(function (res) {
        var j = res.j || {};
        var list = j.models || [];
        var current = keep || "";
        if (!current && list.length) current = list[0];
        fillModelSelect(selectId, customId, list, current);
        // The server filled an empty field with a suggested model: remember
        // that this is an unsaved choice, so "test" saves it first.
        if ((current || "") !== before) markDirty();
        if (state) {
          if (j.ok) {
            state.textContent = j.note
              ? j.note
              : list.length + " مدل" +
                (j.filtered ? " (از " + j.total + ")" : "") + " — از خود ارائه‌دهنده";
          } else {
            state.textContent = "فهرست زنده نیامد" +
              (j.error ? " (" + j.error + ")" : "") +
              "؛ پیشنهادهای ثابت نشان داده شد.";
          }
        }
        if (typeof done === "function") done();
      });
  }

  function fillVoiceDatalist(provider) {
    var google = isGoogle(provider);
    var voices = google
      ? (S.tts_voices_gemini || [])
      : (S.tts_voices || []);
    fillDatalist("tts-voices", voices);
    var input = el("tts-voice");
    if (!input) return;
    var value = (input.value || "").trim();
    var openaiVoices = S.tts_voices || [];
    var geminiVoices = S.tts_voices_gemini || [];
    // Gemini rejects OpenAI voice names (alloy…) and OpenAI rejects Gemini
    // names (Kore…), so move to a valid default when the provider changes.
    if (google && (!value || openaiVoices.indexOf(value) >= 0) && voices.length) {
      input.value = voices[0];
    } else if (!google && geminiVoices.indexOf(value) >= 0 && openaiVoices.length) {
      input.value = openaiVoices[0];
    }
  }

  function renderActivities() {
    var stages = S.config.stages || {};
    setRadio("listen-mode", stages.listen || "local");
    setRadio("speak-mode", stages.speak || "local");
    applyModePanels();

    var stt = S.config.stt_api || {};
    var tts = S.config.tts_api || {};
    providerSelect("stt-provider", "stt", stt.provider || "");
    providerSelect("tts-provider", "tts", tts.provider || "");

    el("stt-url").value = stt.base_url || "";
    el("tts-url").value = tts.base_url || "";
    el("tts-voice").value = tts.voice || "";
    el("tts-primary").value = (S.config.tts && S.config.tts.primary) || "ava";

    fillDatalist("stt-models", S.stt_models || []);
    fillDatalist("tts-models", S.tts_models || []);
    fillVoiceDatalist(findProvider(stt.provider || ""));

    loadModels(stt.provider || "", "stt", "stt-model", "stt-model-custom",
      "stt-models-state", stt.model || "", function () { renderApiChain("stt"); });
    loadModels(tts.provider || "", "tts", "tts-model", "tts-model-custom",
      "tts-models-state", tts.model || "", function () { renderApiChain("tts"); });

    sttChain = ((S.config.stt_api || {}).fallbacks || []).slice();
    ttsChain = ((S.config.tts_api || {}).fallbacks || []).slice();
    chainProviderOptions("stt-add-provider", "stt");
    chainProviderOptions("tts-add-provider", "tts");
    loadChainModels("stt");
    loadChainModels("tts");
    renderApiChain("stt");
    renderApiChain("tts");
  }

  // ---- audio API chains ---------------------------------------------------
  function chainArray(kind) { return kind === "stt" ? sttChain : ttsChain; }

  function chainProviderOptions(selectId, capability) {
    var sel = el(selectId);
    if (!sel) return;
    var usable = (S.config.providers || []).filter(function (p) {
      return capsOf(p).indexOf(capability) >= 0;
    });
    sel.innerHTML = usable.length
      ? usable.map(function (p) {
          return "<option value='" + esc(p.id) + "'>" + esc(p.name) + "</option>";
        }).join("")
      : "<option value=''>— ارائه‌دهندهٔ سازگار نیست —</option>";
  }

  function loadChainModels(kind) {
    var sel = el(kind + "-add-provider");
    var list = el(kind + "-add-models");
    if (!sel || !list) return;
    var pid = sel.value;
    if (!pid) { list.innerHTML = ""; return; }
    api("/api/providers/" + encodeURIComponent(pid) + "/models?capability=" + kind)
      .then(function (res) {
        var j = res.j || {};
        fillDatalist(kind + "-add-models", j.models || []);
      });
  }

  function chainLabel(entry, kind) {
    var p = findProvider(entry.provider);
    var bits = [p ? p.name : (entry.provider || "—"), entry.model || "—"];
    if (kind === "tts" && entry.voice) bits.push(entry.voice);
    return bits.join(" · ");
  }

  function localChainLabel(kind) {
    if (kind === "tts") {
      var primary = (S.config.tts && S.config.tts.primary) || "ava";
      return {
        tinyava: "tiny-ava v2",
        ava: "Ava",
        piper: "Piper"
      }[primary] || primary;
    }
    var active = (S.local_models || []).filter(function (m) {
      return m.kind !== "tts" && m.active;
    })[0];
    if (active) return active.name;
    return (S.config.stt && S.config.stt.local_model) || "Shenava";
  }

  function renderApiChain(kind) {
    var ul = el(kind + "-chain");
    if (!ul) return;
    ul.innerHTML = "";
    var arr = chainArray(kind);
    var primary = {
      provider: el(kind + "-provider").value,
      model: modelValue(kind + "-model", kind + "-model-custom"),
      base_url: el(kind + "-url").value.trim()
    };
    if (kind === "tts") primary.voice = el("tts-voice").value.trim();

    function row(label, tagText, tagClass, fixed) {
      var li = document.createElement("li");
      if (fixed) li.className = "is-fixed";
      var span = document.createElement("span");
      span.className = "chain-label";
      span.textContent = label;
      li.appendChild(span);
      if (tagText) {
        var tag = document.createElement("span");
        tag.className = "tag" + (tagClass ? " " + tagClass : "");
        tag.textContent = tagText;
        li.appendChild(tag);
      }
      ul.appendChild(li);
      return li;
    }

    row(
      primary.provider || primary.model
        ? chainLabel(primary, kind)
        : "انتخاب نشده",
      "اصلی"
    );
    arr.forEach(function (entry, index) {
      var li = row(chainLabel(entry, kind), "جایگزین");
      function btn(text, fn, danger) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "small" + (danger ? " danger" : "");
        b.textContent = text;
        b.onclick = fn;
        li.appendChild(b);
      }
      btn("↑", function () {
        if (index > 0) {
          var t = arr[index - 1]; arr[index - 1] = arr[index]; arr[index] = t;
          renderApiChain(kind); markDirty();
        }
      });
      btn("↓", function () {
        if (index < arr.length - 1) {
          var t = arr[index + 1]; arr[index + 1] = arr[index]; arr[index] = t;
          renderApiChain(kind); markDirty();
        }
      });
      btn("✕", function () {
        arr.splice(index, 1); renderApiChain(kind); markDirty();
      }, true);
    });
    if (modeOf(kind === "stt" ? "listen-mode" : "speak-mode") === "auto") {
      // The fixed last row is the local engine. For speaking it also carries
      // the voice picker, because the local panel is hidden in «خودکار» and
      // this row is where the fallback voice actually comes from.
      var localLi = document.createElement("li");
      localLi.className = "is-fixed";
      var localName = document.createElement("span");
      localName.className = "chain-label";
      localName.textContent = "لوکال · " + localChainLabel(kind);
      localLi.appendChild(localName);
      if (kind === "tts") {
        var voiceSel = document.createElement("select");
        voiceSel.className = "chain-voice";
        voiceSel.setAttribute("aria-label", "صدای لوکال");
        [["tinyava", "tiny-ava v2"], ["ava", "Ava"], ["piper", "Piper"]]
          .forEach(function (opt) {
            var o = document.createElement("option");
            o.value = opt[0];
            o.textContent = opt[1];
            voiceSel.appendChild(o);
          });
        voiceSel.value = el("tts-primary").value || "tinyava";
        voiceSel.onchange = function () {
          // Keep the (hidden) panel select and the saved config in step.
          el("tts-primary").value = voiceSel.value;
          if (S.config.tts) S.config.tts.primary = voiceSel.value;
          markDirty();
          renderApiChain(kind);
        };
        localLi.appendChild(voiceSel);
      }
      var localTag = document.createElement("span");
      localTag.className = "tag local";
      localTag.textContent = "پایانی";
      localLi.appendChild(localTag);
      ul.appendChild(localLi);
    }
  }

  function addChainEntry(kind) {
    var arr = chainArray(kind);
    var out = el(kind + "-add-result");
    var provider = el(kind + "-add-provider").value;
    var model = el(kind + "-add-model").value.trim();
    var url = el(kind + "-add-url").value.trim();
    var entry = { provider: provider, model: model, base_url: url };
    if (kind === "tts") entry.voice = el("tts-add-voice").value.trim();
    if (!provider || !model) {
      if (out) { out.className = "muted bad"; out.textContent = "ارائه‌دهنده و مدل را مشخص کن."; }
      return;
    }
    var dup = arr.some(function (e) {
      return e.provider === entry.provider && e.model === entry.model;
    });
    if (dup) {
      if (out) { out.className = "muted bad"; out.textContent = "این مدل از قبل در زنجیره است."; }
      return;
    }
    arr.push(entry);
    el(kind + "-add-model").value = "";
    el(kind + "-add-url").value = "";
    if (kind === "tts") el("tts-add-voice").value = "";
    if (out) { out.className = "muted save-good"; out.textContent = "به زنجیره اضافه شد."; }
    renderApiChain(kind);
    markDirty();
  }

  // ---- brain --------------------------------------------------------------
  function updateBrainNote() {
    var id = el("brain-model").value;
    var m = findModel(id);
    var note = el("brain-provider-note");
    if (!m) {
      note.textContent = "هنوز مدلی اضافه نشده است؛ از بخش «مدل‌های مغز» یکی اضافه کن.";
      return;
    }
    var p = findProvider(m.provider);
    if (!p) {
      note.textContent = "ارائه‌دهندهٔ این مدل پیدا نشد.";
      return;
    }
    var k = (S.key_status || {})[p.id] || {};
    note.textContent = "از " + p.name + " — " + p.base_url +
      " — کلید: " + (p.type === "local" ? "لازم نیست" : (k.set ? "تنظیم شده" : "تنظیم نشده"));
  }

  function renderBrain() {
    var sel = el("brain-model");
    var models = S.config.models || [];
    sel.innerHTML = models.length
      ? models.map(function (m) {
          var p = findProvider(m.provider);
          return "<option value=\"" + esc(m.id) + "\"" +
            (m.id === S.config.active_model ? " selected" : "") + ">" +
            esc(m.label || m.id) + " — " + esc(p ? p.name : m.provider) + "</option>";
        }).join("")
      : "<option value=''>— هیچ مدلی نیست —</option>";
    updateBrainNote();

    chain = (S.config.fallback_chain || []).filter(function (id) { return !!findModel(id); });
    renderChain();
  }

  function renderChain() {
    var ul = el("fallback-list");
    ul.innerHTML = "";
    if (!chain.length) {
      ul.innerHTML = "<li class='muted'>خالی — فقط مدل اصلی امتحان می‌شود.</li>";
      return;
    }
    chain.forEach(function (id, index) {
      var li = document.createElement("li");
      var name = document.createElement("span");
      name.className = "chain-name";
      name.textContent = (index + 1) + ". " + id;
      li.appendChild(name);

      function addBtn(text, fn, danger) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "small" + (danger ? " danger" : "");
        b.textContent = text;
        b.onclick = fn;
        li.appendChild(b);
      }
      addBtn("↑", function () {
        if (index > 0) {
          var t = chain[index - 1]; chain[index - 1] = chain[index]; chain[index] = t;
          renderChain(); markDirty();
        }
      });
      addBtn("↓", function () {
        if (index < chain.length - 1) {
          var t = chain[index + 1]; chain[index + 1] = chain[index]; chain[index] = t;
          renderChain(); markDirty();
        }
      });
      addBtn("✕", function () {
        chain.splice(index, 1); renderChain(); syncChainBoxes(); markDirty();
      }, true);
      ul.appendChild(li);
    });
  }

  function syncChainBoxes() {
    var boxes = document.querySelectorAll("#model-list [data-chain]");
    for (var i = 0; i < boxes.length; i++) {
      boxes[i].checked = chain.indexOf(boxes[i].getAttribute("data-chain")) >= 0;
    }
  }

  function renderModels() {
    var wrap = el("model-list");
    wrap.innerHTML = "";
    var models = S.config.models || [];
    if (!models.length) {
      wrap.innerHTML = "<p class='muted'>هنوز مدلی اضافه نشده است.</p>";
    }
    models.forEach(function (m) {
      var p = findProvider(m.provider);
      var active = S.config.active_model === m.id;
      var row = document.createElement("div");
      row.className = "model-row";

      var main = document.createElement("div");
      main.className = "model-main";
      main.innerHTML = "<strong>" + esc(m.label || m.id) + "</strong>" +
        "<span class='mono'>" + esc(m.id) + "</span>" +
        "<span class='badge'>" + esc(p ? p.name : m.provider) + "</span>" +
        (active ? "<span class='chip ready'>فعال</span>" : "");
      row.appendChild(main);

      var actions = document.createElement("div");
      actions.className = "model-actions";

      var actBtn = document.createElement("button");
      actBtn.type = "button";
      actBtn.className = "small";
      actBtn.textContent = active ? "فعال است" : "فعال کن";
      actBtn.disabled = active;
      actBtn.onclick = function () {
        S.config.active_model = m.id;
        el("brain-model").value = m.id;
        updateBrainNote();
        renderModels();
        markDirty();
      };
      actions.appendChild(actBtn);

      var lab = document.createElement("label");
      lab.className = "mini";
      var cb = document.createElement("input");
      cb.type = "checkbox";
      cb.setAttribute("data-chain", m.id);
      cb.checked = chain.indexOf(m.id) >= 0;
      cb.onchange = function () {
        if (cb.checked) {
          if (chain.indexOf(m.id) < 0) chain.push(m.id);
        } else {
          chain = chain.filter(function (x) { return x !== m.id; });
        }
        renderChain(); markDirty();
      };
      lab.appendChild(cb);
      lab.appendChild(document.createTextNode(" در زنجیرهٔ جایگزینی"));
      actions.appendChild(lab);

      var del = document.createElement("button");
      del.type = "button";
      del.className = "small danger";
      del.textContent = "حذف";
      del.onclick = function () {
        if (!confirm("مدل «" + m.id + "» حذف شود؟")) return;
        withSaved(function () {
          api("/api/models/" + encodeURIComponent(m.id), { method: "DELETE" }).then(reload);
        });
      };
      actions.appendChild(del);

      row.appendChild(actions);
      wrap.appendChild(row);
    });

    // Suggested OpenRouter free models.
    var suggested = el("suggested-models");
    suggested.innerHTML = "";
    (S.known_free_models || []).forEach(function (m) {
      var already = !!findModel(m.id);
      var div = document.createElement("div");
      div.className = "suggestion";
      div.innerHTML = "<span><span class='mono'>" + esc(m.id) + "</span> " +
        "<span class='muted'>" + esc(m.note || m.modality || "") + "</span></span>";
      var b = document.createElement("button");
      b.type = "button";
      b.className = "small";
      b.textContent = already ? "افزوده شده" : "افزودن";
      b.disabled = already;
      b.onclick = function () { addSuggested(m.id); };
      div.appendChild(b);
      suggested.appendChild(div);
    });
    el("free-checked").textContent = S.free_list_checked || "";
  }

  function addSuggested(modelId) {
    var provider = findProvider("openrouter");
    if (!provider) {
      provider = (S.config.providers || []).filter(function (p) {
        return capsOf(p).indexOf("chat") >= 0;
      })[0];
    }
    if (!provider) {
      alert("اول یک ارائه‌دهنده اضافه کن.");
      return;
    }
    withSaved(function () {
      postJSON("/api/models", {
        id: modelId, provider: provider.id, label: modelId
      }).then(function (res) {
        if (!res.ok) { alert(res.j.error || "خطا"); return; }
        reload();
      });
    });
  }

  // ---- providers ----------------------------------------------------------
  function renderProviders() {
    var wrap = el("provider-list");
    wrap.innerHTML = "";
    var keys = S.key_status || {};
    (S.config.providers || []).forEach(function (p) {
      var k = keys[p.id] || {};
      var card = document.createElement("div");
      card.className = "provider-card";

      var caps = capsOf(p).map(function (c) {
        return "<span class='cap'>" + esc(capLabel(c)) + "</span>";
      }).join("");

      var keyHtml;
      if (p.type === "local" || !p.key_env) {
        keyHtml = "<span class='chip'>کلید لازم نیست</span>";
      } else {
        keyHtml = "<span class='chip " + (k.set ? "ready" : "error") + "'>" +
          (k.set ? "کلید: " + esc(k.masked || "••••") : "کلید تنظیم نشده") + "</span>" +
          "<input type='password' placeholder='کلید جدید' data-key-input='" + esc(p.id) + "'>" +
          "<button type='button' class='small' data-key-save='" + esc(p.id) + "'>ذخیرهٔ کلید</button>" +
          (k.set ? "<button type='button' class='small danger' data-key-del='" + esc(p.id) + "'>حذف کلید</button>" : "");
      }

      card.innerHTML =
        "<div class='provider-top'><strong>" + esc(p.name) + "</strong>" +
        "<span class='badge'>" + esc(p.type) + "</span>" +
        "<span class='caps'>" + caps + "</span></div>" +
        "<div class='mono'>" + esc(p.base_url) + "</div>" +
        "<div class='key-row'>" + keyHtml + "</div>" +
        "<div class='row'>" +
        "<button type='button' class='small' data-test-provider='" + esc(p.id) + "'>تست اتصال</button>" +
        "<span class='muted' data-test-result='" + esc(p.id) + "'></span>" +
        "<button type='button' class='small danger' data-del-provider='" + esc(p.id) + "'>حذف ارائه‌دهنده</button>" +
        "</div>";
      wrap.appendChild(card);
    });

    wrap.querySelectorAll("[data-key-save]").forEach(function (b) {
      b.onclick = function () {
        var pid = b.getAttribute("data-key-save");
        var input = wrap.querySelector("[data-key-input='" + pid + "']");
        if (!input || !input.value.trim()) { alert("کلید را بنویس."); return; }
        postJSON("/api/tokens", { provider: pid, key: input.value.trim() }).then(function (res) {
          if (!res.ok) { alert(res.j.error || "خطا"); return; }
          input.value = "";
          reload();
        });
      };
    });
    wrap.querySelectorAll("[data-key-input]").forEach(function (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") {
          var btn = wrap.querySelector("[data-key-save='" + input.getAttribute("data-key-input") + "']");
          if (btn) btn.click();
        }
      });
    });
    wrap.querySelectorAll("[data-key-del]").forEach(function (b) {
      b.onclick = function () {
        if (!confirm("کلید این ارائه‌دهنده حذف شود؟")) return;
        api("/api/tokens/" + encodeURIComponent(b.getAttribute("data-key-del")), { method: "DELETE" })
          .then(reload);
      };
    });
    wrap.querySelectorAll("[data-test-provider]").forEach(function (b) {
      b.onclick = function () {
        var pid = b.getAttribute("data-test-provider");
        var out = wrap.querySelector("[data-test-result='" + pid + "']");
        out.textContent = "…در حال تست";
        withSaved(function () {
          postJSON("/api/providers/" + encodeURIComponent(pid) + "/test").then(function (res) {
            var j = res.j || {};
            out.textContent = j.ok ? j.detail : ("نشد: " + (j.error || j.detail || "خطا"));
            out.className = "muted " + (j.ok ? "ok" : "bad");
          });
        });
      };
    });
    wrap.querySelectorAll("[data-del-provider]").forEach(function (b) {
      b.onclick = function () {
        if (!confirm("این ارائه‌دهنده حذف شود؟")) return;
        var pid = b.getAttribute("data-del-provider");
        withSaved(function () {
          api("/api/providers/" + encodeURIComponent(pid), { method: "DELETE" })
            .then(function (res) {
              if (!res.ok) { alert(res.j.error || "خطا"); return; }
              reload();
            });
        });
      };
    });
  }

  function renderPresets() {
    var sel = el("preset-select");
    var presets = S.presets || [];
    sel.innerHTML = "<option value=''>— انتخاب قالب —</option>" +
      presets.map(function (p) {
        return "<option value=\"" + esc(p.id) + "\">" + esc(p.name) + "</option>";
      }).join("");

    renderCaps(["chat"]);
    sel.onchange = function () {
      var preset = byId(presets, sel.value);
      if (!preset) return;
      if (preset.id !== "custom") el("new-provider-name").value = preset.name;
      el("new-provider-type").value = preset.type;
      el("new-provider-url").value = preset.base_url;
      el("new-provider-keyenv").value = preset.key_env;
      el("new-provider-key").disabled = preset.type === "local";
      el("preset-note").textContent = preset.note || "";
      renderCaps(preset.capabilities || ["chat"]);
    };
  }

  function renderCaps(selected) {
    var wrap = el("new-provider-caps");
    wrap.innerHTML = "";
    (S.capabilities || []).forEach(function (c) {
      var lab = document.createElement("label");
      lab.className = "cap-check";
      var cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = c.id;
      cb.checked = (selected || []).indexOf(c.id) >= 0;
      lab.appendChild(cb);
      lab.appendChild(document.createTextNode(" " + c.label));
      wrap.appendChild(lab);
    });
  }

  // ---- local models -------------------------------------------------------
  function stateLabel(state) {
    switch (state) {
      case "ready": return "آماده";
      case "downloading": return "در حال دانلود";
      case "installing": return "در حال نصب";
      case "pending": return "نیمه‌نصب";
      case "unavailable": return "نصب‌شدنی نیست";
      case "failed": return "ناموفق";
      case "missing": return "نصب نشده";
      default: return "نامشخص";
    }
  }
  function stateLevel(state) {
    if (state === "ready") return "ready";
    if (state === "downloading" || state === "installing" || state === "pending") return "warn";
    return "error";
  }

  function renderLocal() {
    var models = S.models || {};
    var catalogue = S.local_models || [];
    var updates = S.updates || {};
    var wrap = el("local-models");
    wrap.innerHTML = "";

    catalogue.forEach(function (m) {
      var state = (models[m.id] || {}).state || (m.installed ? "ready" : "missing");
      var card = document.createElement("div");
      card.className = "local-card";
      var chips = "<span class='chip " + stateLevel(state) + "'>" +
        esc(stateLabel(state)) + "</span>";
      var localVoice = (S.config && S.config.tts && S.config.tts.primary) || "";
      var isActive = m.active || (m.kind === "tts" && localVoice === "tinyava");
      if (isActive) chips += " <span class='chip ready'>فعال</span>";
      var meta = m.size_mb + " مگابایت · " + m.license +
        (m.streaming ? " · streaming" : "");
      card.innerHTML =
        "<div class='local-top'><strong>" + esc(m.name) + "</strong>" + chips + "</div>" +
        "<p class='muted'>" + esc(m.note || "") + "</p>" +
        "<p class='muted'>" + esc(meta) + "</p>";
      if (m.runtime_detail) {
        var warn = document.createElement("p");
        warn.className = "muted bad";
        warn.textContent = m.runtime_detail;
        card.appendChild(warn);
      }

      var row = document.createElement("div");
      row.className = "row";
      if (!m.installed) {
        var dl = document.createElement("button");
        dl.type = "button";
        dl.className = "small";
        dl.textContent = state === "downloading"
          ? "در حال دانلود…"
          : "دانلود (" + m.size_mb + " مگابایت)";
        dl.disabled = !m.runtime_ok || state === "downloading";
        dl.onclick = function () { installModel(m.id); };
        row.appendChild(dl);
      } else {
        if (m.kind === "tts") {
          var ttsNote = document.createElement("p");
          ttsNote.className = "muted";
          ttsNote.textContent = isActive
            ? "tiny-ava برای گفتن فعال است."
            : "مدل گفتار است؛ برای استفاده، از کشویی «صدای اصلی» در بخش «گفتن» انتخابش کن.";
          row.appendChild(ttsNote);
        } else if (!m.active) {
          var act = document.createElement("button");
          act.type = "button";
          act.className = "small";
          act.textContent = "فعال‌سازی";
          act.disabled = !m.runtime_ok;
          act.onclick = function () { activateLocal(m.id); };
          row.appendChild(act);
        }
        var up = updates[m.id];
        if (up && up.update) {
          var ub = document.createElement("button");
          ub.type = "button";
          ub.className = "small";
          ub.textContent = "به‌روزرسانی";
          ub.onclick = function () { installModel(m.id); };
          row.appendChild(ub);
        }
      }
      card.appendChild(row);
      wrap.appendChild(card);
    });

    [["piper", "Piper", "گفتن لوکال"],
     ["ava", "Ava", "گفتن لوکال (آزمایشی)"]].forEach(function (spec) {
      var key = spec[0];
      var m = models[key] || {};
      var card = document.createElement("div");
      card.className = "local-card";
      card.innerHTML =
        "<div class='local-top'><strong>" + spec[1] + "</strong>" +
        "<span class='chip " + stateLevel(m.state) + "'>" + esc(stateLabel(m.state)) + "</span></div>" +
        "<p class='muted'>" + spec[2] + " — " + esc(m.detail || "") + "</p>";
      if (m.state !== "unavailable") {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "small";
        b.textContent = m.state === "ready" ? "نصب دوباره" : "نصب";
        b.onclick = function () { installModel(key); };
        card.appendChild(b);
      }
      wrap.appendChild(card);
    });

    setChip(el("shenava-chip"), stateLevel((models.shenava || {}).state),
      stateLabel((models.shenava || {}).state));
    var localName = el("listen-local-model");
    if (localName) localName.textContent = "مدل فعال: " + localChainLabel("stt");
    setChip(el("piper-chip"), stateLevel((models.piper || {}).state),
      stateLabel((models.piper || {}).state));
    setChip(el("ava-chip"), stateLevel((models.ava || {}).state),
      stateLabel((models.ava || {}).state));
  }

  function activateLocal(id) {
    postJSON("/api/models/local/select", { id: id }).then(function (res) {
      if (!res.ok) {
        alert(res.j.error || "فعال‌سازی ممکن نشد.");
        if (res.j.needs_install) installModel(id);
        return;
      }
      S.local_models = res.j.local_models || S.local_models;
      if (res.j.readiness) S.readiness = res.j.readiness;
      renderLocal();
      renderReadiness();
      setSaveState("مدل شنیدن فعال شد.", "good");
    });
  }

  function checkModelUpdates() {
    var out = el("update-status");
    if (out) { out.className = "muted"; out.textContent = "در حال بررسی…"; }
    postJSON("/api/models/local/check-updates", { force: true }).then(function (res) {
      if (!res.ok) {
        if (out) { out.className = "muted bad"; out.textContent = "بررسی ممکن نشد: " + (res.j.error || ""); }
        return;
      }
      S.updates = res.j.models || {};
      renderLocal();
      var ups = 0, ok = 0, bad = 0;
      Object.keys(S.updates).forEach(function (k) {
        var e = S.updates[k];
        if (e.update) ups++;
        else if (e.remote_sha) ok++;
        else bad++;
      });
      if (out) {
        out.className = "muted";
        out.textContent = ups ? (ups + " به‌روزرسانی موجود است.") :
          (bad ? "بعضی مخزن‌ها بررسی نشد." : (ok ? "همه به‌روز است." : "مدلی نصب نیست."));
      }
    });
  }

  var installTimer = null;
  function installModel(which) {
    postJSON("/api/models/install", { which: which }).then(function (res) {
      if (!res.ok) { alert(res.j.error || "خطا"); return; }
      setSaveState("نصب شروع شد؛ وضعیت هر چند ثانیه تازه می‌شود.", "warn");
      startInstallPolling();
    });
  }
  function startInstallPolling() {
    if (installTimer) clearInterval(installTimer);
    installTimer = setInterval(function () {
      api("/api/models/install/status").then(function (res) {
        S.models = res.j || S.models;
        renderLocal();
        var states = Object.keys(S.models).map(function (k) { return S.models[k].state; });
        if (states.indexOf("downloading") === -1 && states.indexOf("installing") === -1) {
          clearInterval(installTimer);
          installTimer = null;
          reload();
        }
      });
    }, 3000);
  }

  // ---- advanced -----------------------------------------------------------
  function renderAdvanced() {
    el("system-prompt").value = S.config.system_prompt || "";
    el("gateway-category").value = (S.config.gateway && S.config.gateway.category) || "";
    el("rewrite-toggle").checked = !!(S.config.gateway && S.config.gateway.rewrite_prompts);
    loadLog();
  }

  function loadLog() {
    api("/api/gateway/log").then(function (res) {
      var log = res.j || [];
      el("gateway-log").textContent = log.length
        ? log.map(function (e) {
            return (e.ts || "") + " — " + e.from + " ← " + e.to + " (" + e.reason + ")" +
              "، خلاصه منتقل شد: " + (e.summary_carried ? "بله" : "خیر");
          }).join("\n")
        : "هنوز تعویضی ثبت نشده است.";
    });
  }

  // ---- microphone test for the listening stage ---------------------------
  var rec = { ctx: null, stream: null, proc: null, src: null, chunks: [], timer: null, running: false };

  function encodeWAV(samples, sampleRate) {
    var buffer = new ArrayBuffer(44 + samples.length * 2);
    var view = new DataView(buffer);
    var offset = 0;
    function ws(s) { for (var i = 0; i < s.length; i++) view.setUint8(offset++, s.charCodeAt(i)); }
    function u32(v) { view.setUint32(offset, v, true); offset += 4; }
    function u16(v) { view.setUint16(offset, v, true); offset += 2; }
    ws("RIFF"); u32(36 + samples.length * 2); ws("WAVE");
    ws("fmt "); u32(16); u16(1); u16(1);
    u32(sampleRate); u32(sampleRate * 2); u16(2); u16(16);
    ws("data"); u32(samples.length * 2);
    for (var i = 0; i < samples.length; i++) {
      var s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
      offset += 2;
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  function resample(samples, fromRate, toRate) {
    if (!samples.length || fromRate === toRate) return samples;
    var n = Math.round(samples.length * toRate / fromRate);
    var out = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var pos = i * (samples.length - 1) / (n - 1 || 1);
      var j = Math.floor(pos);
      var frac = pos - j;
      var a = samples[j] || 0;
      var b = samples[Math.min(j + 1, samples.length - 1)] || 0;
      out[i] = a + (b - a) * frac;
    }
    return out;
  }

  function mergeChunks(chunks) {
    var total = 0;
    chunks.forEach(function (c) { total += c.length; });
    var out = new Float32Array(total);
    var off = 0;
    chunks.forEach(function (c) { out.set(c, off); off += c.length; });
    return out;
  }

  function stopMic() {
    if (rec.proc) rec.proc.disconnect();
    if (rec.src) rec.src.disconnect();
    if (rec.stream) rec.stream.getTracks().forEach(function (t) { t.stop(); });
    if (rec.ctx) { try { rec.ctx.close(); } catch (e) {} }
    rec.proc = rec.src = rec.stream = rec.ctx = null;
  }

  function finishStt() {
    if (!rec.running) return;
    rec.running = false;
    if (rec.timer) { clearTimeout(rec.timer); rec.timer = null; }
    var btn = el("test-stt");
    var out = el("stt-test-result");
    var rate = (rec.ctx && rec.ctx.sampleRate) || 16000;
    var samples = resample(mergeChunks(rec.chunks), rate, 16000);
    rec.chunks = [];
    stopMic();
    btn.textContent = "🎙 تست شنیدن";
    if (samples.length < 1600) {
      out.textContent = "خیلی کوتاه بود؛ دوباره امتحان کن.";
      out.className = "muted bad";
      return;
    }
    var wav = encodeWAV(samples, 16000);
    var form = new FormData();
    form.append("audio", wav, "stt-test.wav");
    out.textContent = "…در حال شنیدن";
    out.className = "muted";
    withSaved(function () {
      fetch("/api/voice/test-stt", { method: "POST", body: form })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          var j = res.j || {};
          if (!res.ok) {
            out.textContent = "نشد: " + (j.error || "خطا");
            out.className = "muted bad";
            return;
          }
          out.textContent = j.text
            ? "شنیدم: «" + j.text + "» (" + j.engine + ")"
            : "چیزی شنیده نشد؛ بلندتر یا نزدیک‌تر بگو.";
          out.className = "muted " + (j.text ? "ok" : "bad");
        })
        .catch(function (e) {
          out.textContent = "خطای اتصال: " + e.message;
          out.className = "muted bad";
        });
    });
  }

  function testStt() {
    var btn = el("test-stt");
    var out = el("stt-test-result");
    if (rec.running) { finishStt(); return; }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      out.textContent = "این مرورگر میکروفون را پشتیبانی نمی‌کند.";
      out.className = "muted bad";
      return;
    }
    out.textContent = "…دسترسی به میکروفون";
    out.className = "muted";
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      rec.stream = stream;
      rec.chunks = [];
      rec.running = true;
      rec.ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      rec.src = rec.ctx.createMediaStreamSource(stream);
      rec.proc = rec.ctx.createScriptProcessor(4096, 1, 1);
      rec.proc.onaudioprocess = function (e) {
        rec.chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      };
      rec.src.connect(rec.proc);
      rec.proc.connect(rec.ctx.destination);
      btn.textContent = "⏹ پایان و ارسال";
      out.textContent = "۳ ثانیه به فارسی حرف بزن…";
      rec.timer = setTimeout(finishStt, 3000);
    }).catch(function (e) {
      out.textContent = "میکروفون ممکن نشد: " + e.message;
      out.className = "muted bad";
    });
  }

  // ---- save / reload ------------------------------------------------------
  function collect() {
    var active = el("brain-model").value;
    var model = findModel(active);
    var provider = model ? findProvider(model.provider) : null;
    return {
      stages: {
        listen: modeOf("listen-mode"),
        brain: provider && provider.type === "local" ? "local" : "api",
        speak: modeOf("speak-mode")
      },
      stt_api: {
        provider: el("stt-provider").value,
        model: modelValue("stt-model", "stt-model-custom"),
        base_url: el("stt-url").value.trim(),
        fallbacks: sttChain.slice()
      },
      tts_api: {
        provider: el("tts-provider").value,
        model: modelValue("tts-model", "tts-model-custom"),
        base_url: el("tts-url").value.trim(),
        voice: el("tts-voice").value.trim() || "alloy",
        fallbacks: ttsChain.slice()
      },
      tts: { primary: el("tts-primary").value, fallback: "piper" },
      active_model: active,
      fallback_chain: chain.slice(),
      system_prompt: el("system-prompt").value,
      gateway: {
        rewrite_prompts: el("rewrite-toggle").checked,
        category: el("gateway-category").value.trim() || "general"
      },
      live: {
        enabled: el("live-enabled").checked,
        provider: (document.querySelector('input[name="live-provider"]:checked') || {}).value || "",
        model: el("live-model").value.trim(),
        voice: el("live-voice").value.trim(),
        instructions: el("live-instructions").value.trim(),
        vad_silence_ms:
          (S.config.live && S.config.live.vad_silence_ms) || 500
      }
    };
  }

  // ---- live call ----------------------------------------------------------
  function liveKindOf(pid) {
    var kind = "";
    (S.live_providers || []).forEach(function (item) {
      if (item.id === pid) kind = item.kind || "";
    });
    return kind;
  }

  function fillLiveLists(kind) {
    var models = (S.live_models || {})[kind] || [];
    var voices = (S.live_voices || {})[kind] || [];
    el("live-models").innerHTML = models.map(function (m) {
      return "<option value='" + esc(m) + "'></option>";
    }).join("");
    el("live-voices").innerHTML = voices.map(function (v) {
      return "<option value='" + esc(v) + "'></option>";
    }).join("");
  }

  function renderLive() {
    var live = (S.config && S.config.live) || {};
    var providers = S.live_providers || [];
    var list = el("live-provider-list");
    var pending = "";
    list.innerHTML = "";
    if (!providers.length) {
      list.innerHTML =
        "<p class='muted'>هیچ ارائه‌دهنده‌ای قابلیت «مکالمهٔ لایو» ندارد. " +
        "از بخش ارائه‌دهنده‌ها یکی از قالب‌های OpenAI یا Google Gemini را اضافه کن.</p>";
    } else {
      try { pending = sessionStorage.getItem("live.pending") || ""; } catch (e) { /* private */ }
      if (pending) {
        try { sessionStorage.removeItem("live.pending"); } catch (e) { /* private */ }
        if (providers.some(function (p) { return p.id === pending; })) {
          live.provider = pending;
          live.model = "";
          live.voice = "";
        }
      }
      var chosen = live.provider || providers[0].id;
      providers.forEach(function (p) {
        var row = document.createElement("label");
        row.className = "live-provider";
        var chip = p.key_set
          ? "<span class='chip ready'>کلید آماده</span>"
          : "<span class='chip error'>کلید نیست</span>";
        row.innerHTML =
          "<input type='radio' name='live-provider' value='" + esc(p.id) + "'" +
          (p.id === chosen ? " checked" : "") + "> <strong>" + esc(p.name) +
          "</strong> " + chip + " <span class='muted'>" + esc(p.kind || "") + "</span>";
        list.appendChild(row);
      });
    }
    el("live-enabled").checked = !!live.enabled;
    var kind = liveKindOf(live.provider || (providers[0] && providers[0].id));
    fillLiveLists(kind);
    el("live-model").value = live.model ||
      ((S.live_models || {})[kind] || [])[0] || "";
    el("live-voice").value = live.voice ||
      ((S.live_voices || {})[kind] || [])[0] || "";
    el("live-instructions").value = live.instructions || "";
    var anyKey = providers.some(function (p) { return p.key_set; });
    setChip(
      el("live-chip"),
      live.enabled && anyKey ? "ready" : providers.length ? "warn" : "error",
      live.enabled ? (anyKey ? "فعال" : "کلید لازم است") : "خاموش"
    );

    // Live-capable presets for the add/replace box.
    var sel = el("live-add-preset");
    if (sel) {
      var presets = (S.presets || []).filter(function (p) {
        return (p.capabilities || []).indexOf("live") >= 0;
      });
      sel.innerHTML = presets.map(function (p) {
        return "<option value='" + esc(p.id) + "'>" + esc(p.name) + "</option>";
      }).join("");
    }

    var hint = el("live-hint");
    if (hint) {
      hint.textContent = providers.length
        ? "در حالت لایو، صفحهٔ گفت‌وگو فقط از همین ارائه‌دهنده استفاده می‌کند؛ مدل‌های لوکال کنار می‌روند."
        : "برای فعال‌کردن، از کادر «افزودن یا جایگزینی ارائه‌دهندهٔ لایو» یکی از قالب‌های OpenAI یا Gemini را با کلید اضافه کن.";
    }
  }

  function livePayload() {
    return {
      enabled: el("live-enabled").checked,
      provider: (document.querySelector('input[name="live-provider"]:checked') || {}).value || "",
      model: el("live-model").value.trim(),
      voice: el("live-voice").value.trim(),
      instructions: el("live-instructions").value.trim(),
      vad_silence_ms: (S.config.live && S.config.live.vad_silence_ms) || 500
    };
  }

  function testLive() {
    var out = el("live-test-result");
    if (out) { out.className = "muted"; out.textContent = "در حال تست API و مدل…"; }
    postJSON("/api/live/test", { live: livePayload() }).then(function (res) {
      var r = res.j || {};
      if (!out) return;
      if (r.ok) {
        out.className = "muted save-good";
        out.textContent =
          "✅ سالم است — " + (r.provider || r.kind || "") +
          " · " + (r.model || "") +
          (r.ready_ms != null ? " · آماده در " + r.ready_ms + "ms" : "") +
          (r.audio_bytes ? " · " + Math.round(r.audio_bytes / 2) + " نمونه صدا" : "") +
          (r.text ? " · «" + r.text.slice(0, 60) + "»" : "");
      } else {
        out.className = "muted bad";
        out.textContent = "⛔ " + (r.detail || res.j.error || "تست ناموفق بود.");
      }
    });
  }

  function addLiveProvider() {
    var out = el("live-add-result");
    var preset = el("live-add-preset").value;
    var key = el("live-add-key").value.trim();
    if (out) { out.className = "muted"; out.textContent = "در حال افزودن…"; }
    postJSON("/api/live/provider", { preset_id: preset, key: key }).then(function (res) {
      var r = res.j || {};
      if (!r.ok) {
        if (out) { out.className = "muted bad"; out.textContent = "⛔ " + (r.error || "افزودن نشد."); }
        return;
      }
      el("live-add-key").value = "";
      if (out) {
        out.className = "muted save-good";
        out.textContent = (r.reused ? "به‌روزرسانی شد: " : "اضافه شد: ") +
          ((r.provider && r.provider.name) || "");
      }
      if (r.provider && r.provider.id) {
        try { sessionStorage.setItem("live.pending", r.provider.id); } catch (e) { /* private */ }
      }
      reload();
    });
  }

  function save(quiet) {
    setSaveState("در حال ذخیره…", "warn");
    return postJSON("/api/settings", collect()).then(function (res) {
      if (!res.ok) {
        setSaveState("خطا: " + (res.j.error || "ذخیره نشد"), "bad");
        if (!quiet) alert(res.j.error || "ذخیره نشد.");
        return res;
      }
      dirty = false;
      toast("ذخیره شد ✓");
      setTimeout(function () { if (!dirty) setSaveState("آماده", "good"); }, 2500);
      return res;
    });
  }

  function withSaved(fn) {
    // Run the immediate action even if the pending settings do not save:
    // the user may be adding the very provider that fixes them.
    if (!dirty) { fn(); return; }
    save(true).then(function () { fn(); });
  }

  function reload() {
    return api("/api/settings").then(function (res) {
      if (!res.ok) { setSaveState("خطا در خواندن تنظیمات", "bad"); return; }
      S = res.j;
      dirty = false;
      renderAll();
      setSaveState("آماده", "good");
    });
  }

  function renderAll() {
    renderReadiness();
    renderActivities();
    renderBrain();
    renderModels();
    renderProviders();
    renderPresets();
    renderLocal();
    renderLive();
    renderAdvanced();
    bindModelProvider();
  }

  // ---- wiring -------------------------------------------------------------
  function bindDirty(id) {
    var node = el(id);
    if (!node) return;
    node.addEventListener("input", markDirty);
    node.addEventListener("change", markDirty);
  }

  function loadNewModelList(pid) {
    var state = el("new-model-state");
    if (!pid) { fillDatalist("new-model-ids", []); if (state) state.textContent = ""; return; }
    if (state) state.textContent = "…در حال گرفتن فهرست";
    api("/api/providers/" + encodeURIComponent(pid) + "/models?capability=chat")
      .then(function (res) {
        var j = res.j || {};
        fillDatalist("new-model-ids", j.models || []);
        if (state) {
          state.textContent = j.ok
            ? (j.models || []).length + " مدل برای انتخاب"
            : "فهرست زنده نیامد" + (j.error ? " (" + j.error + ")" : "");
        }
      });
  }

  function bindModelProvider() {
    var sel = el("new-model-provider");
    sel.innerHTML = (S.config.providers || []).map(function (p) {
      return "<option value=\"" + esc(p.id) + "\">" + esc(p.name) + "</option>";
    }).join("") || "<option value=''>—</option>";
    loadNewModelList(sel.value);
  }

  function init() {
    [
      "stt-url", "tts-voice", "tts-url", "tts-primary", "brain-model",
      "system-prompt", "gateway-category", "rewrite-toggle",
      "stt-model-custom", "tts-model-custom",
      "stt-add-model", "stt-add-url", "tts-add-model", "tts-add-url", "tts-add-voice"
    ].forEach(bindDirty);

    bindCustomToggle("stt-model", "stt-model-custom");
    bindCustomToggle("tts-model", "tts-model-custom");

    document.querySelectorAll('input[name="listen-mode"], input[name="speak-mode"]')
      .forEach(function (r) {
        r.addEventListener("change", function () {
          applyModePanels();
          renderApiChain("stt");
          renderApiChain("tts");
          markDirty();
        });
      });

    ["live-model", "live-voice", "live-instructions"].forEach(bindDirty);
    el("live-enabled").addEventListener("change", markDirty);
    el("live-provider-list").addEventListener("change", function (e) {
      if (!e.target || e.target.name !== "live-provider") return;
      var kind = liveKindOf(e.target.value);
      fillLiveLists(kind);
      el("live-model").value = ((S.live_models || {})[kind] || [])[0] || "";
      el("live-voice").value = ((S.live_voices || {})[kind] || [])[0] || "";
      markDirty();
    });
    if (el("live-test")) el("live-test").onclick = testLive;
    if (el("live-add-btn")) el("live-add-btn").onclick = addLiveProvider;

    el("stt-provider").addEventListener("change", function () {
      loadModels(this.value, "stt", "stt-model", "stt-model-custom",
        "stt-models-state", "", function () { renderApiChain("stt"); });
      renderApiChain("stt");
      markDirty();
    });
    el("tts-provider").addEventListener("change", function () {
      var p = findProvider(this.value);
      fillVoiceDatalist(p);
      loadModels(this.value, "tts", "tts-model", "tts-model-custom",
        "tts-models-state", "", function () { renderApiChain("tts"); });
      renderApiChain("tts");
      markDirty();
    });
    ["stt-model", "stt-url"].forEach(function (id) {
      el(id).addEventListener("change", function () { renderApiChain("stt"); });
    });
    ["tts-model", "tts-url", "tts-voice"].forEach(function (id) {
      el(id).addEventListener("change", function () { renderApiChain("tts"); });
    });
    ["stt", "tts"].forEach(function (kind) {
      var addBtn = el(kind + "-add-btn");
      if (addBtn) addBtn.onclick = function () { addChainEntry(kind); };
      var addProvider = el(kind + "-add-provider");
      if (addProvider) {
        addProvider.addEventListener("change", function () { loadChainModels(kind); });
      }
    });
    el("new-model-provider").addEventListener("change", function () {
      loadNewModelList(this.value);
    });

    el("brain-model").addEventListener("change", updateBrainNote);
    el("test-stt").addEventListener("click", testStt);

    el("save-settings").onclick = function () {
      save(false).then(function (res) { if (res && res.ok) reload(); });
    };

    el("add-provider").onclick = function () {
      var caps = [];
      document.querySelectorAll("#new-provider-caps input:checked").forEach(function (cb) {
        caps.push(cb.value);
      });
      var body = {
        name: el("new-provider-name").value,
        type: el("new-provider-type").value,
        base_url: el("new-provider-url").value,
        key_env: el("new-provider-keyenv").value,
        capabilities: caps,
        key: el("new-provider-key").value
      };
      withSaved(function () {
        postJSON("/api/providers", body).then(function (res) {
          if (!res.ok) { alert(res.j.error || "خطا"); return; }
          el("new-provider-key").value = "";
          el("new-provider-name").value = "";
          el("new-provider-url").value = "";
          el("new-provider-keyenv").value = "";
          reload();
        });
      });
    };

    el("add-model").onclick = function () {
      var body = {
        id: el("new-model-id").value,
        provider: el("new-model-provider").value,
        label: el("new-model-label").value
      };
      withSaved(function () {
        postJSON("/api/models", body).then(function (res) {
          if (!res.ok) { alert(res.j.error || "خطا"); return; }
          el("new-model-id").value = "";
          el("new-model-label").value = "";
          reload();
        });
      });
    };

    el("test-brain").onclick = function () {
      var out = el("brain-test-result");
      out.textContent = "…در حال تست";
      out.className = "muted";
      withSaved(function () {
        postJSON("/api/test/brain").then(function (res) {
          var j = res.j || {};
          if (!res.ok || !j.ok) {
            out.textContent = "نشد: " + (j.error || "خطا");
            out.className = "muted bad";
            return;
          }
          out.textContent = "«" + j.reply + "» — " + j.model_used + " در " + j.seconds + "s";
          out.className = "muted ok";
        });
      });
    };

    el("test-tts").onclick = function () {
      var out = el("tts-test-result");
      out.textContent = "…در حال تست";
      out.className = "muted";
      withSaved(function () {
        postJSON("/api/tts", { text: "سلام، این یک آزمایش صدا است." }).then(function (res) {
          var j = res.j || {};
          if (!res.ok || !j.audio) {
            out.textContent = "نشد: " + (j.error || "خطا");
            out.className = "muted bad";
            return;
          }
          out.textContent = "صدا ساخته شد (" + (j.engine || "?") + ")";
          out.className = "muted ok";
          var player = new Audio(j.audio);
          player.play().catch(function () {});
        });
      });
    };

    el("test-ava").onclick = function () {
      el("ava-result").textContent = "…در حال تست";
      postJSON("/api/voice/test-ava").then(function (res) {
        var j = res.j || {};
        el("ava-result").textContent = (res.ok && j.ok)
          ? "Ava صدا ساخت."
          : ("نشد: " + (j.error || "خطا"));
      });
    };

    // Install buttons inside the activity cards (local install cards are
    // wired when rendered).
    document.querySelectorAll("[data-install]").forEach(function (b) {
      b.addEventListener("click", function () { installModel(b.getAttribute("data-install")); });
    });

    el("check-updates").addEventListener("click", checkModelUpdates);

    reload();
  }

  init();
})();
