/*
 * 参加者の画面の操作を，ページを読み込み直さずに反映する．
 *
 * data-ajax を付けたフォームだけが対象である．送信の結果（サーバが返す新しい
 * ページ）から，決まった領域（id="flash", "input", "reviews", "bar"）だけを
 * 差し替える．保存の処理はサーバ側のままなので，JavaScript が使えない環境では
 * 通常のフォーム送信として同じように動く．
 *
 * 差し替えで押したボタンが入れ替わってもキーボードの位置を失わないよう，同じ id の
 * 要素にフォーカスを戻す．操作の結果（件数やエラー）は，差し替えない読み上げ用の領域
 * （id="announce"）に書き，スクリーンリーダーに伝える．
 *
 * 差し替えの前に開いていたトピック，既存の記述，文のメニューは，差し替えのあとも開いたままにする．
 * トピックや既存の記述を開いた・閉じたことはサーバに送る（予備調査で見方を調べるため）．
 * 文のメニューを開いたこと，書き込み欄で書き始めたことも送る（記録の操作時間を求めるため）．
 * 別のフォームの未保存の入力は差し替え後も保持する．送信は直列化し，失敗時に自動再送しない．
 * 差し替えで開き直したときは送らない．画面を離れたこと・戻ったことも送る（課題時間から
 * 画面を離れた時間を除いた感度分析のため）．
 */
(function () {
  "use strict";

  var REGIONS = ["flash", "input", "reviews", "bar"];
  var TRACKED = "details.topic, details.existing";
  var KEEP_OPEN = TRACKED + ", details.sentence, details.cond-edit, details.scenario-ref";
  var known = {}; // 要素の id → 最後に送った開閉の状態
  var pending = false;
  var dirty = new WeakSet();
  var savedDrafts = new Map(); // 特徴の絞り込みで一時的に非表示になった文の入力も保持する

  document.addEventListener("input", function (event) {
    if (event.target.form) {
      dirty.add(event.target.form);
    }
  });
  document.addEventListener("change", function (event) {
    if (event.target.form) {
      dirty.add(event.target.form);
    }
  });

  function formKey(form) {
    var span = form.querySelector('input[name="span_id"], input[name="target"], input[name="record_id"]');
    return form.action + "|" + (span ? span.value : form.id);
  }

  function drafts(except) {
    if (except) {
      savedDrafts.delete(formKey(except));
    }
    document.querySelectorAll("form[data-ajax]").forEach(function (form) {
      if (form === except || !dirty.has(form)) {
        return;
      }
      savedDrafts.set(formKey(form), Array.from(form.elements).map(function (el) {
        return { name: el.name, value: el.value, checked: el.checked };
      }));
    });
    return savedDrafts;
  }

  function openIds() {
    var ids = [];
    document.querySelectorAll(KEEP_OPEN).forEach(function (d) {
      if (d.open && d.id) {
        ids.push(d.id);
      }
    });
    return ids;
  }

  function openCards() {
    var ids = [];
    document.querySelectorAll(".react-card.open").forEach(function (c) {
      ids.push(c.id);
    });
    return ids;
  }

  function announce(text) {
    var region = document.getElementById("announce");
    if (!region) {
      return;
    }
    region.textContent = "";
    // 同じ文でも読み上げられるよう，少し遅らせて書き込む
    window.setTimeout(function () {
      region.textContent = text;
    }, 50);
  }

  function swap(html, submitted) {
    var keepOpen = openIds();
    var keepCards = openCards();
    var next = new DOMParser().parseFromString(html, "text/html");
    // 保存エラーの場合は送信したフォームも復元する．成功時だけサーバの値を採用する．
    var saved = drafts(next.querySelector("#flash .flag") ? null : submitted);
    REGIONS.forEach(function (id) {
      var incoming = next.getElementById(id);
      var current = document.getElementById(id);
      if (incoming && current) {
        current.replaceWith(incoming);
      }
    });
    document.querySelectorAll("form[data-ajax]").forEach(function (form) {
      var values = saved.get(formKey(form));
      if (!values) {
        return;
      }
      Array.from(form.elements).forEach(function (el, i) {
        var value = values[i];
        if (value && value.name === el.name && el.type !== "hidden" && el.tagName !== "BUTTON") {
          el.value = value.value;
          if (typeof value.checked === "boolean") {
            el.checked = value.checked;
          }
        }
      });
      dirty.add(form);
    });
    keepOpen.forEach(function (id) {
      var d = document.getElementById(id);
      if (d) {
        known[id] = true;
        d.open = true;
      }
    });
    keepCards.forEach(function (id) {
      var c = document.getElementById(id);
      if (c) {
        c.classList.add("open");
      }
    });
  }

  function setBusy(form, busy) {
    form.querySelectorAll("button, input, textarea, select").forEach(function (b) {
      b.disabled = busy;
    });
    form.classList.toggle("busy", busy);
  }

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (pending) {
      event.preventDefault();
      announce("保存中です．少し待ってから操作してください．");
      return;
    }
    if (!(form instanceof HTMLFormElement) || !form.hasAttribute("data-ajax")) {
      return;
    }
    event.preventDefault();
    var focusSelector = form.getAttribute("data-focus");
    // 送信中はボタンを無効にするのでフォーカスが外れる．押したボタンを先に覚えておく．
    var pressed = (event.submitter && event.submitter.id) ||
      (document.activeElement && document.activeElement.id) || "";
    var body = new FormData(form);
    // FormData(form) は押した送信ボタンを含めない．取り消し等の操作も明示的に送る．
    if (event.submitter && event.submitter.name) {
      body.append(event.submitter.name, event.submitter.value);
    }
    pending = true;
    setBusy(form, true);
    fetch(form.action, {
      method: "POST",
      body: body,
      credentials: "same-origin",
      headers: { "X-Requested-With": "fetch" },
    })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("save failed");
        }
        var landed = new URL(response.url);
        if (landed.pathname !== window.location.pathname) {
          window.location.assign(response.url);
          return null;
        }
        return response.text();
      })
      .then(function (html) {
        if (html === null) {
          return;
        }
        var y = window.scrollY;
        var active = pressed;
        swap(html, form);
        window.scrollTo(0, y);
        var target = focusSelector ? document.querySelector(focusSelector) : null;
        if (!target && active) {
          target = document.getElementById(active);
        }
        if (!target) {
          target = document.getElementById("input");
        }
        if (target) {
          target.focus({ preventScroll: true });
        }
        var error = document.querySelector("#flash .flag");
        var count = document.getElementById("bar-count");
        announce(error ? error.textContent : (count ? count.textContent.replace(/\s+/g, "") : ""));
      })
      .catch(function () {
        // サーバが保存済みで応答だけ失われた可能性がある．自動再送は二重記録を作る．
        var message = "保存結果を確認できませんでした．入力は画面に残しています．再送する前に接続と保存済みの一覧を確認してください．";
        var flash = document.getElementById("flash");
        if (flash) {
          var warning = document.createElement("p");
          warning.className = "flag";
          warning.setAttribute("role", "alert");
          warning.textContent = message;
          flash.replaceChildren(warning);
        }
        announce(message);
      })
      .finally(function () {
        setBusy(form, false);
        pending = false;
      });
  });

  function send(name, target) {
    var input = document.getElementById("input");
    var phase = input && input.getAttribute("data-phase");
    if (!phase) {
      return;
    }
    var body = new FormData();
    body.append("name", name);
    body.append("target", target);
    fetch("/p/task/" + phase + "/event", {
      method: "POST",
      body: body,
      credentials: "same-origin",
      keepalive: true,
    }).catch(function () {});
  }

  document.addEventListener("toggle", function (event) {
    var d = event.target;
    if (!(d instanceof HTMLDetailsElement)) {
      return;
    }
    // 文への記録：ひとつの文のメニューを開いたら，ほかの文のメニューは閉じる．
    if (d.classList.contains("sentence")) {
      if (d.open) {
        document.querySelectorAll("details.sentence[open]").forEach(function (other) {
          if (other !== d) {
            other.open = false;
          }
        });
      }
      if (d.id && known[d.id] !== d.open) {
        known[d.id] = d.open;
        if (d.open) {
          send(d.getAttribute("data-event") || "sentence_open", d.getAttribute("data-span") || "");
        }
      }
      return;
    }
    // 画面の下から課題文を開いた・閉じたことを残す（課題文にどれだけ頼ったかを方式ごとに比べる）．
    if (d.classList.contains("scenario-ref")) {
      if (known[d.id] !== d.open) {
        known[d.id] = d.open;
        send(d.open ? "scenario_open" : "scenario_close", "");
      }
      return;
    }
    if (!d.matches(TRACKED) || !d.id) {
      return;
    }
    if (known[d.id] === d.open) {
      return; // 差し替えで開き直しただけ
    }
    known[d.id] = d.open;
    if (d.classList.contains("topic")) {
      send(d.open ? "topic_open" : "topic_close", d.getAttribute("data-topic") || "");
    } else if (d.open) {
      send("existing_open", d.getAttribute("data-item") || "");
    }
  }, true);

  // 反応のカードを開く．ほかのカードは閉じる．開いたことを操作の始まりとして送る．
  function openCard(id, mark, focus) {
    document.querySelectorAll(".react-card.open").forEach(function (c) {
      if (c.id !== id) {
        c.classList.remove("open");
      }
    });
    var card = document.getElementById(id);
    if (!card) {
      return;
    }
    var wasOpen = card.classList.contains("open");
    card.classList.add("open");
    // 開いたカードがどの記述のものかを，記述の枠で示す．
    document.querySelectorAll("a.mention-mark.is-open").forEach(function (m) { m.classList.remove("is-open"); });
    document.querySelectorAll('a[data-open="' + id + '"]').forEach(function (m) { m.classList.add("is-open"); });
    if (!wasOpen && mark) {
      send(mark.getAttribute("data-event") || "sentence_open", mark.getAttribute("data-span") || "");
    }
    if (focus) {
      var first = card.querySelector("button");
      if (first) {
        first.focus();
      }
    }
  }

  // 強調した記述を押したら，その記述の反応のカードを開く．×で閉じる．
  document.addEventListener("click", function (event) {
    var el = event.target instanceof Element ? event.target : null;
    var link = el ? el.closest("a[data-open]") : null;
    if (link) {
      event.preventDefault();
      openCard(link.getAttribute("data-open"), link, true);
      return;
    }
    var close = el ? el.closest("[data-close]") : null;
    if (close) {
      event.preventDefault();
      var card = close.closest(".react-card");
      if (card) {
        card.classList.remove("open");
        var mark = document.querySelector('a[data-open="' + card.id + '"]');
        document.querySelectorAll("a.mention-mark.is-open").forEach(function (m) { m.classList.remove("is-open"); });
        if (mark) {
          mark.focus();
        }
      }
    }
  });

  // JavaScript のない送信から戻ったとき（#m-… に移動したとき）も，そのカードを開いておく．
  if (window.location.hash && document.getElementById(window.location.hash.slice(1)) &&
      document.getElementById(window.location.hash.slice(1)).classList.contains("react-card")) {
    openCard(window.location.hash.slice(1), null, false);
  }

  // 依頼の候補は，選んだ時点で保存する（「どれでもない」は書いてから保存の操作をする）．
  document.documentElement.classList.add("js");
  document.addEventListener("change", function (event) {
    var el = event.target;
    if (el instanceof HTMLInputElement && el.hasAttribute("data-autosubmit") && el.checked && el.form) {
      if (typeof el.form.requestSubmit === "function") {
        el.form.requestSubmit();
      } else {
        el.form.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
      }
    }
  });

  // 書き込み欄で書き始めた（欄に入った）ことを送る．
  document.addEventListener("focusin", function (event) {
    var el = event.target;
    if (el instanceof HTMLElement && el.hasAttribute("data-compose")) {
      send("compose_start", el.id || "");
    }
  });

  document.addEventListener("visibilitychange", function () {
    send(document.visibilityState === "hidden" ? "page_hidden" : "page_visible", "");
  });

  // 制限時間：サーバが渡した残りの秒数から画面で数える．差し替えで新しい値が来たら合わせ直す．
  // 0になったら次の画面へ移る（サーバが相を制限時間で終えて，アンケートへ送る）．
  // JavaScript がなくても，サーバは制限時間を過ぎた最初の要求で相を終える．
  var deadline = null;
  var warned = false;
  var leaving = false;
  function tick() {
    var timer = document.getElementById("time-left");
    if (!timer) {
      return;
    }
    if (timer.getAttribute("data-synced") !== "1") {
      deadline = Date.now() + Number(timer.getAttribute("data-remaining") || 0) * 1000;
      timer.setAttribute("data-synced", "1");
    }
    var left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    var clock = timer.querySelector("[data-clock]");
    if (clock) {
      clock.textContent = Math.floor(left / 60) + "分" + String(left % 60).padStart(2, "0") + "秒";
    }
    timer.classList.toggle("low", left < 60);
    if (left <= 60 && left > 0 && !warned) {
      warned = true;
      announce("残り時間は1分です．");
    }
    if (left <= 0 && !leaving) {
      leaving = true;
      // 端末とサーバの時計のずれを見込んで少し待つ．
      window.setTimeout(function () { window.location.assign("/p/next"); }, 1500);
    }
  }
  if (document.getElementById("time-left")) {
    tick();
    window.setInterval(tick, 1000);
  }

  // 最初から開いているもの（JavaScript のない送信で開いたトピック）は，開いた操作として数えない．
  document.querySelectorAll(KEEP_OPEN).forEach(function (d) {
    if (d.id) {
      known[d.id] = d.open;
    }
  });
  // 非表示中の再読込後も，前の page_hidden を閉じられるよう現在の状態を記録する．
  send(document.visibilityState === "hidden" ? "page_hidden" : "page_visible", "");
})();
