// 削除ボタンを押したときに確認する。
// TODOのタイトルは data-title 属性から読む（HTMLの中に直接スクリプトを書かないため、記号を含むタイトルでも安全）。
document.querySelectorAll("form.js-confirm-delete").forEach((form) => {
  form.addEventListener("submit", (event) => {
    const title = form.dataset.title || "このTODO";
    if (!window.confirm(`「${title}」を削除しますか？`)) {
      event.preventDefault();
    }
  });
});

// 開閉できる欄（<details data-remember="名前">）の開いた・閉じた状態を、このブラウザに覚えておく。
// （完了・未完了を切り替えるとページを読み込み直すので、覚えておかないと毎回閉じてしまう）
document.querySelectorAll("details[data-remember]").forEach((details) => {
  const key = `open:${details.dataset.remember}`;
  try {
    if (localStorage.getItem(key) === "1") details.open = true;
  } catch (e) {
    // 保存できない設定のブラウザでは、最初の状態（閉じた状態）のまま
  }
  details.addEventListener("toggle", () => {
    try {
      localStorage.setItem(key, details.open ? "1" : "0");
    } catch (e) {
      // 何もしない
    }
  });
});

// 取り消せない操作の前に確認する（文言は data-message 属性から読む）。
document.querySelectorAll("form.js-confirm").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.message || "実行しますか？")) {
      event.preventDefault();
    }
  });
});

// TODOのタイトルを入力すると、業務を推定して選択欄に入れる。
// ユーザーが選択欄を自分で変えたら、それ以降は上書きしない。
document.querySelectorAll("form.js-estimate").forEach((form) => {
  const titleInput = form.querySelector("input[name=title]");
  const select = form.querySelector("select[name=work_item]");
  const hint = form.querySelector(".estimate-hint");
  if (!titleInput || !select) return;

  let userChose = false;
  let timer = null;
  let lastTitle = "";

  select.addEventListener("change", () => {
    userChose = true;
    if (hint) hint.textContent = "";
  });

  const showHint = (text) => {
    if (hint) hint.textContent = text;
  };

  const update = async () => {
    const title = titleInput.value.trim();
    if (userChose || title === lastTitle) return;
    lastTitle = title;
    if (title === "") {
      select.value = "auto";
      showHint("");
      return;
    }
    try {
      const url = `${form.dataset.estimateUrl}?title=${encodeURIComponent(title)}`;
      const response = await fetch(url, { headers: { Accept: "application/json" } });
      if (!response.ok || userChose || titleInput.value.trim() !== title) return;
      const data = await response.json();
      if (data.work_item_id) {
        select.value = String(data.work_item_id);
        showHint(`業務を「${data.name}」と推定しました。違っていたら選び直してください。`);
      } else {
        select.value = "other";
        showHint("当てはまる業務が見つからないため「その他」にしました。必要なら選び直してください。");
      }
    } catch (e) {
      // 推定できなくても登録はできる（サーバー側で自動判定する）
      select.value = "auto";
      showHint("");
    }
  };

  titleInput.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(update, 300);
  });
});

// 達成率の動物とバー：前に見たときの達成率の位置から、今の位置まで進める。
// （完了を押すとページを読み込み直すので、前の値をこのタブに覚えておく）
document.querySelectorAll(".progress-item[data-progress-key]").forEach((item) => {
  const key = `rate:${item.dataset.progressKey}`;
  const rate = Number(item.dataset.rate);
  let previous = null;
  try {
    previous = sessionStorage.getItem(key);
    sessionStorage.setItem(key, String(rate));
  } catch (e) {
    // 保存できない設定のブラウザでは、動かさずに今の位置に出す
  }
  // 下がったとき（TODOを追加したときなど）は後ろ向きに走らないよう、すぐ今の位置に出す
  if (previous === null || Number(previous) >= rate) return;

  const runner = item.querySelector(".runner");
  item.classList.add("no-transition"); // 前の位置へは一瞬で戻す
  item.style.setProperty("--rate", Number(previous) / 100);
  item.getBoundingClientRect(); // 前の位置をいったん描かせてから動かす
  item.classList.remove("no-transition");
  runner.classList.add("moving");
  runner.addEventListener("transitionend", () => runner.classList.remove("moving"), { once: true });
  item.style.setProperty("--rate", rate / 100);
});
