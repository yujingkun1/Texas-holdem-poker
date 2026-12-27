(() => {
  const esc = (value) => String(value).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  const suitClass = { "♠": "spade", "♥": "heart", "♦": "diamond", "♣": "club" };
  const mahjongNames = {
    "1m": "一万", "2m": "二万", "3m": "三万", "4m": "四万", "5m": "五万", "6m": "六万", "7m": "七万", "8m": "八万", "9m": "九万",
    "1p": "一筒", "2p": "二筒", "3p": "三筒", "4p": "四筒", "5p": "五筒", "6p": "六筒", "7p": "七筒", "8p": "八筒", "9p": "九筒",
    "1s": "一条", "2s": "二条", "3s": "三条", "4s": "四条", "5s": "五条", "6s": "六条", "7s": "七条", "8s": "八条", "9s": "九条",
    E: "东", S: "南", W: "西", N: "北", P: "白", F: "发", C: "中",
  };
  const unoNames = { skip: "跳过", reverse: "反转", draw2: "+2", wild: "变色", wild4: "+4" };
  const unoColors = { red: "uno-red", yellow: "uno-yellow", green: "uno-green", blue: "uno-blue", wild: "uno-wild" };

  function standardMarkup(card) {
    if (card === "小王" || card === "大王") {
      return `<span class="joker-mark ${card === "大王" ? "joker-big" : "joker-small"}"><b>${esc(card)}</b><i>JOKER</i></span>`;
    }
    const value = String(card);
    const suit = value.slice(-1);
    const rank = value.slice(0, -1);
    const cls = suitClass[suit] || "spade";
    const pip = suit;
    return `<span class="card-corner"><b>${esc(rank)}</b><i>${pip}</i></span><span class="card-pip">${pip}</span><span class="card-corner card-corner-bottom"><b>${esc(rank)}</b><i>${pip}</i></span>`;
  }

  function unoMarkup(card) {
    const [color, raw] = String(card).split(":");
    const value = unoNames[raw] || raw || "WILD";
    return `<span class="uno-logo">UNO</span><span class="uno-value">${esc(value)}</span><span class="uno-corner">${esc(color.toUpperCase())}</span>`;
  }

  function mahjongMarkup(card) {
    const label = mahjongNames[card] || card;
    const category = String(card).endsWith("m") ? "wan" : String(card).endsWith("p") ? "tong" : String(card).endsWith("s") ? "tiao" : "honor";
    return `<span class="mahjong-glyph ${category}">${esc(label.slice(0, 1))}</span><span class="mahjong-name">${esc(label.slice(1))}</span>`;
  }

  function markup(card) {
    const value = String(card);
    if (value.includes(":")) return { cls: `uno-card ${unoColors[value.split(":")[0]] || "uno-wild"}`, html: unoMarkup(value) };
    if (/^[1-9][mps]$/.test(value) || /^[ESWNPFC]$/.test(value)) return { cls: "mahjong-tile", html: mahjongMarkup(value) };
    return { cls: `playing-card ${suitClass[value.slice(-1)] || "joker-card"}`, html: standardMarkup(value) };
  }

  function button(card, selected = false, extraClass = "") {
    const face = markup(card);
    return `<button type="button" class="hand-card real-card ${face.cls} ${selected ? "selected" : ""} ${extraClass}" data-card="${esc(card)}" aria-label="${esc(card)}">${face.html}</button>`;
  }

  function staticCard(card, extraClass = "") {
    const face = markup(card);
    return `<span class="real-card static-card ${face.cls} ${extraClass}" aria-label="${esc(card)}">${face.html}</span>`;
  }

  window.CardRenderer = { button, staticCard, markup };
})();
