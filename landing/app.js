"use strict";

const icons = new Set("gerais tecnologia games casa pets achadinhos moda eletros".split(" "));
const formats = {
  whatsapp: /^https:\/\/chat\.whatsapp\.com\/[A-Za-z0-9_-]{22}$/,
  telegram: /^https:\/\/t\.me\/(?:\+|joinchat\/)[A-Za-z0-9_-]{12,64}$/
};

function validLink(platform, value) {
  return Object.hasOwn(formats, platform) && typeof value === "string" &&
    formats[platform].test(value) && new URL(value).href === value;
}

function communities(rows) {
  if (!Array.isArray(rows)) throw Error("Formato inválido");
  const seen = new Set();
  return rows.map(row => {
    if (!row || Object.keys(row).sort().join() !==
        "description,icon,id,launched,name,order,telegram,visible,whatsapp" ||
        typeof row.id !== "string" || !/^[a-z][a-z0-9-]{0,39}$/.test(row.id) ||
        seen.has(row.id) || !icons.has(row.icon) || !Number.isSafeInteger(row.order) ||
        ![row.name,row.description].every(s => typeof s === "string" && s.trim() && s.length <= 140) ||
        typeof row.launched !== "boolean" || typeof row.visible !== "boolean")
      throw Error("Comunidade inválida");
    seen.add(row.id);
    const links = Object.keys(formats).filter(key => row.launched && validLink(key,row[key]));
    return {...row,links};
  }).filter(row => row.visible).sort((a,b) => a.order - b.order);
}

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function invite(row,key) {
  const a = element("a", (key === "telegram" ? "Telegram" : "WhatsApp") + " ↗");
  a.className = key;
  a.setAttribute("aria-label", row.name + " — " + a.textContent);
  a.href = row[key];
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function render(rows) {
  const list = document.querySelector("#cards");
  const dialog = document.querySelector("dialog");
  list.replaceChildren();
  if (!rows.length) list.append(element("p","Novas comunidades em breve."));
  for (const row of rows) {
    const card = document.createElement("article");
    const img = document.createElement("img");
    img.alt = "";
    img.src = "/assets/icons/" + row.icon + ".svg";
    card.append(img,element("h3",row.name),element("p",row.description));
    if (!row.links.length) card.append(element("small","Em breve"));
    else if (row.links.length === 1) card.append(invite(row,row.links[0]));
    else {
      const button = element("button","Escolher plataforma →");
      button.setAttribute("aria-label","Escolher plataforma para " + row.name);
      button.setAttribute("aria-haspopup","dialog");
      button.addEventListener("click", () => {
        dialog.querySelector("h2").textContent = row.name;
        dialog.querySelector("div").replaceChildren(...row.links.map(key => invite(row,key)));
        dialog.querySelector("button").onclick = () => dialog.close();
        dialog.onclose = () => button.focus();
        dialog.showModal();
      });
      card.append(button);
    }
    list.append(card);
  }
}

if (typeof module !== "undefined") module.exports = {communities,validLink};
if (typeof document !== "undefined") {
  fetch("/communities.json",{credentials:"omit",redirect:"error"})
    .then(response => response.ok ? response.json() : Promise.reject())
    .then(communities).then(render).catch(() => {
      document.querySelector("#cards").textContent = "Não foi possível carregar as comunidades. Tente novamente mais tarde.";
    });
}
