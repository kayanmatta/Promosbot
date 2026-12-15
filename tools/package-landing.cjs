// Copia apenas os arquivos públicos revisados para uma pasta nova.
const fs = require("node:fs");
const path = require("node:path");
const {communities, validLink} = require("../landing/app.js");
const landing = path.resolve(__dirname, "../landing");
const files = [
  "index.html", "404.html", "privacy.html", "app.js", "styles.css", "_headers", "communities.json",
  ...["favicon.png","kw.webp","small.webp","share.jpg"].map(f => "assets/brand/" + f),
  ..."gerais tecnologia games casa pets achadinhos moda eletros".split(" ").map(f => "assets/icons/" + f + ".svg")
];

function approved(rows) {
  const visible = communities(rows);
  for (const row of rows) {
    for (const key of ["whatsapp","telegram"]) {
      if (row[key] !== null && (!row.visible || !row.launched || !validLink(key,row[key])))
        throw Error("Retire convites inválidos ou não publicados");
    }
  }
  return visible.map(({links, ...row}) => row);
}

function checkTree(root, prefix = "") {
  for (const entry of fs.readdirSync(path.join(root,prefix),{withFileTypes:true})) {
    const file = prefix + entry.name;
    if (entry.isDirectory() && files.some(name => name.startsWith(file + "/"))) {
      checkTree(root,file + "/");
    } else if (!entry.isFile() || !(files.includes(file) || file === "README.md")) {
      throw Error("Arquivo ou diretório inesperado na landing");
    }
  }
}

function build(destination, root = landing) {
  checkTree(root);
  const data = files.map(file => {
    const source = path.join(root,file);
    if (fs.realpathSync(source) !== path.join(fs.realpathSync(root),file))
      throw Error("Caminho inesperado");
    const bytes = fs.readFileSync(source);
    return file === "communities.json" ? JSON.stringify(approved(JSON.parse(bytes))) : bytes;
  });
  fs.mkdirSync(destination);
  files.forEach((file,i) => {
    const target = path.join(destination,file);
    fs.mkdirSync(path.dirname(target),{recursive:true});
    fs.writeFileSync(target,data[i],{flag:"wx"});
  });
}

if (require.main === module) build(process.argv[2]);
module.exports = {approved,build,files};
