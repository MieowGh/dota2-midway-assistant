"use strict";

(() => {
  const catalog = window.MIDWAY;
  const art = window.MIDWAY_ART ?? {};
  const equipment = window.MIDWAY_EQUIPMENT;
  const crafting = window.MIDWAY_CRAFTING;
  const app = document.getElementById("app");
  const siteTitle = "迷乱奇境强化图鉴 · Dota 2";

  if (!Array.isArray(catalog?.records)) {
    app.textContent = "无法读取图鉴数据。请将 catalog.js 与 index.html 放在同一目录。";
    return;
  }

  // AttributePrimary from the local client's scripts/npc/heroes files.
  const attributes = {
    strength: "力量", agility: "敏捷", intelligence: "智力", universal: "全才"
  };
  const attributeGroups = {
    strength: "axe dawnbreaker kunkka largo legion_commander mars shredder spirit_breaker",
    agility: "gyrocopter hoodwink kez mirana sniper troll_warlord ursa",
    intelligence: "bex crystal_maiden dark_seer invoker keeper_of_the_light lina muerta oracle",
    universal: "arc_warden dazzle marci snapfire techies venomancer void_spirit windrunner"
  };
  const primaryAttribute = new Map(Object.entries(attributeGroups).flatMap(
    ([attribute, keys]) => keys.split(" ").map(key => [key, attribute])
  ));
  const englishNames = { bex: "Bex & Bogg", shredder: "Timbersaw", keeper_of_the_light: "Keeper of the Light" };
  const tiers = ["普通", "罕见", "稀有", "传说"];
  const globalTabs = [
    ["blessing", "永久升级"], ["tarot", "塔罗"], ["event", "奇遇"],
    ["eldritch", "邪异"], ["item", "通用物品"], ["antique", "其他古董"]
  ];
  const relicTabs = [["exclusive", "英雄专属"], ["main", "主池共享"], ["flex", "补充池共享"]];
  const densityChoices = {
    antique: [["named", "图标+名称"], ["icons", "纯图标"], ["detailed", "详细卡片"]],
    equipment: [["named", "图标+名称"], ["icons", "纯图标"]],
    relic: [["compact", "紧凑卡片"], ["icons", "图标速览"]]
  };
  const densityPreferences = {};
  for (const [kind, choices] of Object.entries(densityChoices)) {
    let saved;
    try {
      saved = localStorage.getItem("midway.hero." + kind + ".density");
    } catch {
      // Local storage can be unavailable when the page is opened from disk.
    }
    densityPreferences[kind] = choices.some(([value]) => value === saved) ? saved : choices[0][0];
  }
  const equipmentById = new Map(Object.entries(equipment?.items ?? {}).map(([id, item]) =>
    [id, { ...item, category: "equipment" }]
  ));
  const hasEquipment = equipmentById.size > 0;
  const sectionTabs = [["antiques", "古董池"], ["relics", "纪念品池"], ["affixes", "强化词条"]];
  if (hasEquipment) sectionTabs.splice(1, 0, ["equipment", "装备池"]);
  const craftingItems = new Map(Object.entries(crafting?.items ?? {}));
  if (craftingItems.size) sectionTabs.splice(hasEquipment ? 2 : 1, 0, ["crafting", "合成模拟器"]);
  const categoryIcons = { antique: "✦", relic: "✧", hero: "✦", souvenir: "◆",
    equipment: "✚", item: "✚", event: "✧", eldritch: "◈", blessing: "✸", tarot: "◐" };
  const collator = new Intl.Collator("zh-CN");
  const gold = new Intl.NumberFormat("zh-CN");
  const directPurchase = "直接购买 / 无合成配方";
  const recordsByCategory = new Map();
  const heroesByKey = new Map();
  const souvenirByRelic = new Map();
  const byId = new Map(catalog.records.map(record => [record.id, record]));

  for (const record of catalog.records) {
    if (!recordsByCategory.has(record.category)) recordsByCategory.set(record.category, []);
    recordsByCategory.get(record.category).push(record);
    if (record.category === "hero" && !heroesByKey.has(record.hero)) {
      const key = record.hero;
      const english = englishNames[key] ?? key.split("_").map(word =>
        word.charAt(0).toUpperCase() + word.slice(1)
      ).join(" ");
      const attribute = Object.prototype.hasOwnProperty.call(attributes, record.heroAttribute)
        ? record.heroAttribute : primaryAttribute.get(key);
      heroesByKey.set(key, {
        key, name: record.heroName, english, attribute, antiques: [],
        equipment: (equipment?.heroes?.[key] ?? []).map(id => equipmentById.get(id)).filter(Boolean),
        relics: [], affixes: []
      });
    }
  }

  const rows = category => recordsByCategory.get(category) ?? [];
  const heroes = [...heroesByKey.values()].sort((first, second) => collator.compare(first.name, second.name));
  const universalAffixes = ["item", "event", "eldritch"].flatMap(rows);
  for (const record of rows("hero")) heroesByKey.get(record.hero).affixes.push(record);
  for (const record of rows("antique")) {
    for (const owner of record.heroes ?? []) heroesByKey.get(owner.key)?.antiques.push(record);
  }
  for (const record of rows("relic")) {
    for (const owner of record.heroes ?? []) {
      const pool = record.exclusive ? "exclusive" : owner.pool === "main" ? "main" : "flex";
      heroesByKey.get(owner.key)?.relics.push({ record, pool });
    }
  }
  for (const record of rows("souvenir")) {
    for (const id of new Set(record.targetKeys)) {
      if (!souvenirByRelic.has(id)) souvenirByRelic.set(id, []);
      souvenirByRelic.get(id).push(record);
    }
  }

  function element(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined) node.textContent = value;
    return node;
  }

  function normalize(value) {
    return String(value ?? "").normalize("NFKC").toLowerCase().replace(/_/g, " ").trim();
  }

  function terms(query) {
    return normalize(query).split(/\s+/).filter(Boolean);
  }

  function matches(text, words) {
    return words.every(word => text.includes(word));
  }

  const directoryRecords = [...catalog.records, ...equipmentById.values()];
  const searchIndex = new Map(directoryRecords.map(record => [record, normalize([
    record.title, record.english, record.target, record.targetEnglish, record.id, record.description,
    record.eventNpc, record.relatedSkill?.name, record.relatedSkill?.text, record.availability,
    record.blessing?.branch, ...(record.effects ?? []), ...(record.paragraphs ?? []),
    ...(record.targetKeys ?? []), ...(record.stats ?? []).map(stat => stat.label),
    ...(record.recipes ?? []).flatMap(recipe => recipe.components.flatMap(part => [part.name, part.english, part.id]))
  ].filter(Boolean).join(" "))]));

  function route(fields) {
    const params = new URLSearchParams(Object.entries(fields).filter(([, value]) => value)).toString();
    return params ? "#" + params : "#heroes";
  }

  function link(text, fields, className) {
    const node = element("a", className, text);
    node.href = route(fields);
    node.dataset.route = "";
    return node;
  }

  function heroFor(record) {
    const owners = record.hero ? [{ key: record.hero }] : record.heroes ??
      (record.targetKeys ?? []).flatMap(id => byId.get(id)?.heroes ?? []);
    return owners.find(owner => heroesByKey.has(owner.key));
  }

  function entryRoute(record) {
    const owner = heroFor(record);
    return owner
      ? { hero: owner.key, section: record.category === "equipment" ? "equipment" : undefined, entry: record.id }
      : { global: record.category, entry: record.id };
  }

  function image(src, className, width, height, eager = false) {
    if (typeof src !== "string" || !/^art\/[\w./-]+\.(?:png|webp|jpe?g)$/i.test(src)
        || src.split("/").includes("..")) return null;
    const img = element("img", className);
    img.src = src;
    img.alt = "";
    img.width = width;
    img.height = height;
    img.loading = eager ? "eager" : "lazy";
    img.decoding = "async";
    return img;
  }

  function symbol(category) {
    const node = element("span", "entry-symbol", categoryIcons[category] ?? "✦");
    node.setAttribute("aria-hidden", "true");
    return node;
  }

  function entryIcon(record, relicId) {
    if (record.category === "equipment") {
      return image(record.icon, "item-icon", 56, 42) ?? symbol("equipment");
    }
    const itemId = relicId ?? (record.category === "relic" ? record.id : record.targetKeys?.[0]);
    const item = record.category === "antique" ? art.antiqueItems?.[record.id] : art.relics?.[itemId];
    return image(item, "item-icon", 56, 42)
      ?? image(art.heroes?.[record.hero], "affix-portrait", 56, 32)
      ?? symbol(record.category);
  }

  function portrait(hero) {
    return image(art.heroes?.[hero.key], "hero-image", 160, 90, true) ?? symbol("hero");
  }

  function chips(choices, initial, label, onChange) {
    const group = element("div", "chips");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", label);
    for (const [value, title] of choices) {
      const button = element("button", "", title);
      button.type = "button";
      button.setAttribute("aria-pressed", String(value === initial));
      button.addEventListener("click", () => {
        for (const sibling of group.children) sibling.setAttribute("aria-pressed", String(sibling === button));
        onChange(value);
      });
      group.append(button);
    }
    return group;
  }

  function searchField(label, placeholder, value = "") {
    const wrapper = element("label", "search-field");
    const input = element("input");
    input.type = "search";
    input.placeholder = placeholder;
    input.autocomplete = "off";
    input.value = value;
    wrapper.append(element("span", "", label), input);
    return { wrapper, input };
  }

  function selectField(label, options, value = "") {
    const wrapper = element("label", "select-field");
    const select = element("select");
    for (const [key, text] of options) select.add(new Option(text, key));
    select.value = value;
    wrapper.append(element("span", "", label), select);
    return { wrapper, select };
  }

  function heading(title, count) {
    const bar = element("div", "page-heading");
    bar.append(element("h1", "", title));
    if (count) bar.append(count);
    return bar;
  }

  function section(id, title, count) {
    const container = element("section", "content-section");
    const header = element("div", "section-heading");
    container.id = id;
    const name = element("h2", "", title);
    name.id = id + "-title";
    container.setAttribute("aria-labelledby", name.id);
    header.append(name);
    if (count) header.append(element("span", "section-count", count));
    container.append(header);
    return container;
  }

  function poolCounts(hero, overview = false) {
    const list = element("div", "pool-counts");
    const exclusive = hero.relics.filter(item => item.pool === "exclusive").length;
    const labels = [
      "古董 " + hero.antiques.length,
      overview ? "纪念品 " + hero.relics.length + "（专属 " + exclusive + "）" : "专属纪念品 " + exclusive,
      "技能词条 " + hero.affixes.length
    ];
    if (overview && hasEquipment) labels.splice(1, 0, "装备 " + hero.equipment.length);
    for (const label of labels) list.append(element("span", "", label));
    return list;
  }

  function heroTile(hero) {
    const tile = link(undefined, { hero: hero.key }, "portrait-card");
    const media = element("div", "portrait-media");
    media.append(portrait(hero));
    if (hero.attribute) {
      const tag = element("span", "attribute-label", attributes[hero.attribute]);
      tag.dataset.attribute = hero.attribute;
      media.append(tag);
    }
    const meta = element("div", "portrait-meta");
    const title = element("strong", "", hero.name);
    title.title = hero.english;
    meta.append(title, poolCounts(hero));
    tile.append(media, meta);
    return tile;
  }

  function entryTitle(record) {
    return record.target && ["hero", "souvenir"].includes(record.category)
      ? record.target + " · " + record.title : record.title;
  }

  function entryTag(record) {
    if (record.category === "equipment") return "装备池";
    return [catalog.categories?.[record.category], record.heroName || record.eventNpc || record.blessing?.branch,
      record.availability].filter(Boolean).join(" · ");
  }

  function matchPriority(record, query) {
    const title = normalize(record.title);
    const fullTitle = normalize(entryTitle(record));
    if (title === query || fullTitle === query) return 0;
    if (record.category === "equipment" && [record.english, record.id].some(value => normalize(value) === query)) return 0;
    if (title.includes(query) || normalize(record.english).includes(query)) return 1;
    if (fullTitle.includes(query) || normalize(record.targetEnglish).includes(query)) return 2;
    return 3;
  }

  const directoryState = { query: "", attribute: "" };
  function renderDirectory() {
    const total = element("span", "section-count");
    total.setAttribute("role", "status");
    const placeholder = hasEquipment ? "英雄、古董、装备、纪念品或词条" : "英雄中英文名、古董、纪念品或词条";
    const { wrapper, input } = searchField("搜索图鉴", placeholder, directoryState.query);
    const controls = element("div", "directory-controls");
    const grid = element("div", "portrait-grid");
    const lookup = element("section", "lookup");
    const batch = 12;
    let limit = batch;
    let hits = [];

    function showHits() {
      lookup.hidden = !terms(directoryState.query).length;
      if (lookup.hidden) return;
      lookup.replaceChildren(element("h2", "", "条目检索 · " + hits.length + " 项"));
      if (!hits.length) {
        lookup.append(element("p", "empty", "没有匹配的图鉴条目。"));
        return;
      }
      const results = element("ul", "lookup-results");
      for (const record of hits.slice(0, limit)) {
        const target = entryRoute(record);
        const result = link(undefined, target);
        const context = heroesByKey.get(target.hero)?.name ?? "通用图鉴";
        result.append(element("span", "entry-tag", entryTag(record)), element("strong", "", entryTitle(record)),
          element("span", "lookup-context", "查看 · " + context + " →"));
        const item = element("li");
        item.append(result);
        results.append(item);
      }
      lookup.append(results);
      if (limit < hits.length) {
        const more = element("button", "", "显示更多条目");
        more.type = "button";
        more.addEventListener("click", () => {
          const previousLimit = limit;
          limit += batch;
          showHits();
          lookup.querySelectorAll("a")[previousLimit]?.focus();
        });
        lookup.append(more);
      }
    }

    function showHeroes() {
      const words = terms(directoryState.query);
      const visible = heroes.filter(hero => (!directoryState.attribute || hero.attribute === directoryState.attribute)
        && matches(normalize([hero.name, hero.english, hero.key].join(" ")), words));
      total.textContent = visible.length + " / " + heroes.length + " 位英雄";
      grid.replaceChildren(...visible.map(heroTile));
      if (!visible.length) grid.append(element("p", "empty", "没有匹配的英雄。"));
    }

    function search() {
      directoryState.query = input.value;
      const words = terms(input.value);
      const query = words.join(" ");
      limit = batch;
      hits = words.length ? directoryRecords.filter(record => matches(searchIndex.get(record), words))
        .sort((first, second) => matchPriority(first, query) - matchPriority(second, query)) : [];
      showHeroes();
      showHits();
    }

    controls.append(wrapper, chips([["", "全部"], ...Object.entries(attributes)], directoryState.attribute, "主属性", value => {
      directoryState.attribute = value;
      showHeroes();
    }));
    input.addEventListener("input", search);
    app.append(heading("英雄图鉴", total), controls, grid, lookup);
    search();
  }

  function valueText(stat, value) {
    return (stat.plus && value > 0 ? "+" : "") + value + (stat.unit ?? "");
  }

  function valuesText(stat) {
    return (stat.values ?? []).map(value => valueText(stat, value)).join(" / ") || "—";
  }

  function isTiered(stat) {
    return stat.values?.length === tiers.length;
  }

  function statTable(stats, allowTiers = false) {
    if (!stats?.length) return null;
    const wrap = element("div", "stat-wrap");
    const table = element("table", "stat-table");
    const header = table.createTHead().insertRow();
    const hasTiers = allowTiers && stats.some(isTiered);
    const hasIncrement = stats.some(stat => typeof stat.perRarity === "number");
    function column(label, className) {
      const cell = element("th", className, label);
      cell.scope = "col";
      header.append(cell);
    }
    column("效果");
    if (hasTiers) tiers.forEach((tier, index) => column(tier, "tier-" + index));
    else column(hasIncrement ? "基础配置" : "数值");
    if (hasIncrement) column("每档增量");
    const body = table.createTBody();
    for (const stat of stats) {
      const row = body.insertRow();
      const label = element("th", "", stat.label);
      label.scope = "row";
      label.title = stat.key;
      row.append(label);
      if (hasTiers && isTiered(stat)) {
        stat.values.forEach((value, index) => row.append(element("td", "tier-" + index, valueText(stat, value))));
      } else {
        const cell = element("td", "", valuesText(stat));
        if (hasTiers) cell.colSpan = tiers.length;
        row.append(cell);
      }
      if (hasIncrement) {
        const increment = stat.perRarity;
        row.append(element("td", "", typeof increment === "number" ? valueText(stat, increment) : "—"));
      }
    }
    wrap.append(table);
    return wrap;
  }

  function appendStats(container, stats, allowTiers = false) {
    const table = statTable(stats, allowTiers);
    if (table) container.append(table);
  }

  function appendSource(container, record) {
    const source = element("div", "source-meta");
    if (record.english || record.targetEnglish) {
      source.append(element("p", "", [record.targetEnglish, record.english].filter(Boolean).join(" · ")));
    }
    source.append(element("code", "entry-id", record.id));
    if (record.source) source.append(element("p", "", record.source));
    container.append(source);
  }

  function affixCard(record, { addressable = true, relicId, tier = "" } = {}) {
    const card = element("details", "card affix-card");
    if (addressable) card.id = "entry-" + record.id;
    const summary = element("summary", "affix-summary");
    const copy = element("span", "affix-copy");
    copy.append(element("span", "entry-tag", entryTag(record)), element("strong", "", entryTitle(record)));
    const stats = record.stats ?? [];
    const sample = (tier === "" ? stats[0] : stats.find(stat => isTiered(stat) && stat.values[tier] !== 0)) ?? stats[0];
    const preview = sample ? sample.label + " " + valuesText(sample) : record.description;
    if (preview) copy.append(element("span", "entry-preview", preview));
    if (record.blessing) copy.append(element("span", "entry-preview", record.blessing.cost + " 升级点"));
    const plus = element("span", "disclose", "+");
    plus.setAttribute("aria-hidden", "true");
    summary.append(entryIcon(record, relicId), copy, plus);
    const body = element("div", "card-body");
    if (record.description) body.append(element("p", "effect", record.description));
    if (record.blessing) body.append(element("p", "", "节点 " + record.blessing.node +
      " · " + record.blessing.cost + " 升级点" + (record.blessing.start ? " · 起始节点" : "")));
    if (record.targets?.length) {
      for (const target of record.targets) {
        body.append(element("h4", "", target.label));
        appendStats(body, target.stats, true);
      }
    } else {
      appendStats(body, stats, true);
    }
    appendSource(body, record);
    card.append(summary, body);
    return card;
  }

  function cardHead(record, tag, price) {
    const head = element("div", "card-head");
    const copy = element("div");
    copy.append(element("span", "entry-tag", tag), element("h3", "", record.title));
    head.append(entryIcon(record), copy);
    if (price) head.append(element("span", "price", price));
    return head;
  }

  function disclosure(label) {
    const details = element("details", "card-disclosure");
    const body = element("div", "card-body");
    details.append(element("summary", "", label), body);
    return { details, body };
  }

  function ownerLinks(owners, current, sectionId) {
    const links = element("div", "hero-links");
    const sorted = [...(owners ?? [])].sort((first, second) => collator.compare(first.name, second.name));
    for (const owner of sorted) {
      if (owner.key !== current && heroesByKey.has(owner.key)) {
        links.append(link(owner.name, { hero: owner.key, section: sectionId }));
      }
    }
    return links;
  }

  function componentName(part) {
    return part.name + (part.quantity > 1 ? " × " + part.quantity : "");
  }

  function recipeList(recipes, iconFor = part => art.antiqueItems?.[part.id]) {
    const list = element("ol", "recipe-list");
    list.setAttribute("aria-label", "合成配方");
    for (const recipe of recipes) {
      const line = element("li", "recipe");
      if (recipes.length > 1) line.append(element("span", "status-tag", "配方 " + (list.children.length + 1)));
      const ingredients = element("ul", "ingredients");
      for (const part of recipe.components) {
        const ingredient = element("li", "ingredient");
        const icon = image(iconFor(part), "component-icon", 36, 27);
        if (icon) ingredient.append(icon);
        ingredient.append(element("span", "", componentName(part)));
        ingredients.append(ingredient);
      }
      const fee = recipe.scrollCost == null ? "卷轴费用未列出" : "卷轴 " + gold.format(recipe.scrollCost) + " 金";
      line.append(ingredients, element("span", "scroll-fee", fee));
      if (recipe.obsolete) line.append(element("span", "status-tag", "停用配方"));
      list.append(line);
    }
    return list;
  }

  function itemPrice(record) {
    return record.price == null ? "未标价" : "标价 " + gold.format(record.price) + " 金";
  }

  function antiqueCard(record, hero, close, showCrafting) {
    const card = element("article", "card antique-card" + (close ? " pool-panel" : ""));
    card.id = "entry-" + record.id;
    const tag = record.obsolete ? "停用古董" : hero ? "英雄池古董" : "其他古董";
    card.append(cardHead(record, tag, itemPrice(record)));
    if (close) card.append(close);
    if (record.stats?.length) {
      const summary = element("ul", "summary-stats");
      for (const stat of record.stats.slice(0, 3)) {
        summary.append(element("li", "", stat.label + " " + valuesText(stat)));
      }
      card.append(summary);
    }
    const extra = close ? null : disclosure("完整效果与数值");
    const body = extra?.body ?? element("div", "card-body");
    const craftingAction = craftingLauncher(record, showCrafting);
    if (record.recipes?.length) {
      const recipes = recipeList(record.recipes);
      if (close) {
        body.append(element("h4", "", "合成配方"), recipes);
      } else {
        const recipe = disclosure("查看合成配方");
        recipe.body.append(recipes);
        if (craftingAction) recipe.body.append(craftingAction);
        card.append(recipe.details);
      }
    } else {
      body.append(element("p", "effect", "客户端配置未列合成配方。"));
    }
    if (craftingAction && (close || !record.recipes?.length)) body.append(craftingAction);
    for (const effect of record.effects?.length ? record.effects : [record.description].filter(Boolean)) {
      body.append(element("p", "effect", effect));
    }
    appendStats(body, record.stats);
    if (record.extraStats?.length) {
      body.append(element("h4", "", "其他配置数值"));
      appendStats(body, record.extraStats);
    }
    const owners = ownerLinks(record.heroes, hero?.key, "antiques");
    if (owners.children.length) body.append(element("h4", "", "同池英雄"), owners);
    appendSource(body, record);
    card.append(extra?.details ?? body);
    return card;
  }

  function equipmentCard(record, hero, close, showCrafting) {
    const card = element("article", "card equipment-card pool-panel");
    card.id = "equipment-entry-" + record.id;
    const head = element("div", "card-head");
    const title = element("h3", "", record.title);
    title.id = card.id + "-title";
    card.setAttribute("aria-labelledby", title.id);
    const copy = element("div");
    copy.append(title, element("span", "price", itemPrice(record)));
    const icon = image(record.icon, "item-icon equipment-detail-icon", 128, 96, true) ?? symbol("equipment");
    head.append(icon, copy, close);

    const body = element("div", "card-body");
    if (record.recipes?.length) {
      body.append(element("h4", "", "合成配方"), recipeList(record.recipes, part => part.icon));
    } else {
      body.append(element("p", "effect", directPurchase));
    }
    const craftingAction = craftingLauncher(record, showCrafting);
    if (craftingAction) body.append(craftingAction);
    const owners = ownerLinks(record.heroes, hero.key, "equipment");
    if (owners.children.length) body.append(element("h4", "", "同池英雄"), owners);
    appendSource(body, record);
    card.append(head, body);
    return card;
  }

  function relicCard({ record, pool }, hero, close) {
    const card = element("article", "card relic-card");
    card.classList.toggle("exclusive", pool === "exclusive");
    card.classList.toggle("pool-panel", Boolean(close));
    card.id = "entry-" + record.id;
    card.append(cardHead(record, relicTabs.find(([key]) => key === pool)[1]));
    if (close) card.append(close);
    const paragraphs = record.paragraphs?.length ? record.paragraphs : [record.description].filter(Boolean);
    if (paragraphs.length) {
      const summary = element("div", "relic-summary");
      for (const paragraph of paragraphs) summary.append(element("p", "effect", paragraph));
      card.append(summary);
    }
    if (record.relatedSkill?.text) card.append(element("p", "skill-effect", record.relatedSkill.text));
    const affixes = souvenirByRelic.get(record.id) ?? [];
    const extra = close ? null : disclosure("镶嵌词条与配置数值 · " + affixes.length + " 条");
    const body = extra?.body ?? element("div", "card-body");
    if (affixes.length) {
      if (close) body.append(element("h4", "", "镶嵌词条 · " + affixes.length + " 条"));
      const embedded = element("div", "embedded-affixes");
      for (const affix of affixes) embedded.append(affixCard(affix, { addressable: false, relicId: record.id }));
      body.append(embedded);
    }
    body.append(link("在强化词条中筛选该纪念品 →", { hero: hero.key, section: "affixes", relic: record.id }));
    if (record.stats?.length) {
      body.append(element("h4", "", "基础配置数值"));
      appendStats(body, record.stats);
    }
    if (record.relatedSkill?.source) {
      body.append(element("p", "source-meta", "技能配置 · " + record.relatedSkill.source));
    }
    if (record.translated) body.append(element("p", "source-meta", "效果说明根据客户端英文翻译。"));
    const owners = ownerLinks(record.heroes, hero.key, "relics");
    if (owners.children.length) body.append(element("h4", "", "共享英雄"), owners);
    appendSource(body, record);
    card.append(extra?.details ?? body);
    return card;
  }

  function poolDensity(pool, kind, draw) {
    const options = densityChoices[kind];
    const label = pool.querySelector("h2").textContent + "显示方式";
    const control = chips(options, densityPreferences[kind], label, value => {
      if (value === pool.dataset.density) return;
      densityPreferences[kind] = value;
      try {
        localStorage.setItem("midway.hero." + kind + ".density", value);
      } catch {
        // The view still switches when storage is unavailable.
      }
      pool.dataset.density = value;
      draw();
    });
    control.classList.add("density-controls");
    pool.firstElementChild.append(control);
    pool.dataset.density = densityPreferences[kind];
    draw();
  }

  function poolTileGrid(records, kind, density, selection) {
    const grid = element("div", "pool-grid " + kind + "-tiles");
    grid.dataset.density = density;
    for (const record of records) {
      const tile = element("button", "pool-tile");
      tile.type = "button";
      tile.dataset.entry = record.id;
      tile.classList.toggle("exclusive", Boolean(record.exclusive));
      tile.setAttribute("aria-label", record.title);
      tile.setAttribute("aria-controls", selection.slotId);
      if (kind === "antique" || kind === "equipment") {
        const recipe = record.recipes?.[0];
        const parts = recipe?.components.map(componentName);
        const fee = recipe?.scrollCost == null ? "" : " · 卷轴 " + gold.format(recipe.scrollCost) + " 金";
        const craft = parts?.length ? parts.join(" + ") + fee : kind === "equipment" ? directPurchase : record.description;
        tile.title = [record.title, itemPrice(record), craft].filter(Boolean).join("\n");
      } else {
        tile.title = [record.title, record.description, record.relatedSkill?.text].filter(Boolean).join("\n");
      }
      tile.append(entryIcon(record), element("span", "tile-label", record.title));
      tile.addEventListener("click", () => selection.toggle(record.id));
      grid.append(tile);
    }
    return grid;
  }

  function preferredScroll() {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  }

  const craftFilters = [["base", "基础小件"], ["intermediate", "中间件"], ["all", "全部"]];
  const craftShortRoles = { antique: "古董", equipment: "装备", intermediate: "中件", base: "小件" };
  const craftScopeByHero = new Map();
  const craftGold = value => value == null ? "未知" : gold.format(value) + " 金";
  let craftState;

  function craftScope(hero) {
    if (craftScopeByHero.has(hero.key)) return craftScopeByHero.get(hero.key);
    const antiques = new Set(hero.antiques.map(record => record.id));
    const equipment = new Set(hero.equipment.map(record => record.id));
    const roots = new Set([...antiques, ...equipment]);
    const items = new Map();
    const parents = new Map();

    function collect(id) {
      if (items.has(id) || !craftingItems.has(id)) return;
      const item = craftingItems.get(id);
      const recipes = (item.recipes ?? []).filter(recipe =>
        !recipe.obsolete && recipe.components?.length && recipe.components.every(part =>
          part.id !== id && craftingItems.has(part.id) && Number.isSafeInteger(part.quantity) && part.quantity > 0));
      const role = antiques.has(id) ? "antique" : equipment.has(id) ? "equipment" : recipes.length ? "intermediate" : "base";
      items.set(id, { ...item, recipes, role, search: normalize([item.title, item.english, id].join(" ")) });
      for (const recipe of recipes) {
        for (const { id: part } of recipe.components) {
          if (!parents.has(part)) parents.set(part, new Set());
          parents.get(part).add(id);
          collect(part);
        }
      }
    }

    for (const id of roots) collect(id);
    const sorted = [...items.values()].sort((first, second) =>
      (first.price ?? Infinity) - (second.price ?? Infinity) || collator.compare(first.title, second.title));
    for (const item of sorted) {
      const direct = parents.get(item.id) ?? new Set();
      const queue = [...direct];
      const seen = new Set([item.id, ...direct]);
      for (const parent of queue) {
        for (const ancestor of parents.get(parent) ?? []) {
          if (seen.has(ancestor)) continue;
          seen.add(ancestor);
          queue.push(ancestor);
        }
      }

      item.parents = sorted.filter(parent => direct.has(parent.id));
      item.finishers = sorted.filter(target =>
        target.id !== item.id && roots.has(target.id) && seen.has(target.id) && !direct.has(target.id));
      item.finisherCount = item.finishers.length + item.parents.filter(parent => roots.has(parent.id)).length;
    }
    const scope = { items, sorted };
    craftScopeByHero.set(hero.key, scope);
    return scope;
  }

  function craftButton(className, label, activate) {
    const button = element("button", className, label);
    button.type = "button";
    button.addEventListener("click", activate);
    return button;
  }

  function craftingLauncher(record, showCrafting) {
    if (!showCrafting || !craftingItems.has(record.id)) return null;
    return craftButton("craft-action", "在合成树查看 ↘", () => showCrafting(record.id));
  }

  function renderCrafting(hero) {
    const scope = craftScope(hero);
    if (!scope.items.size) return null;
    if (craftState?.hero !== hero.key) {
      const first = scope.sorted.filter(item => item.role === "base")
        .sort((a, b) => b.finisherCount - a.finisherCount)[0] ?? scope.sorted[0];
      craftState = { hero: hero.key, id: first.id, variant: 0, filter: first.role === "base" ? "base" : "all",
        query: "", expanded: false };
    }

    const state = craftState;
    const container = section("crafting", "合成模拟器");
    const layout = element("div", "craft-layout");
    const picker = element("div", "craft-picker");
    picker.setAttribute("role", "group");
    picker.setAttribute("aria-label", "本英雄散件");
    const controls = element("div", "craft-picker-controls");
    const input = element("input", "craft-search");
    input.type = "search";
    input.placeholder = "搜索物品";
    input.setAttribute("aria-label", "搜索物品中文名或英文名");
    input.autocomplete = "off";
    input.value = state.query;
    const filters = chips(craftFilters, state.filter, "物品类别", role => {
      state.filter = role;
      drawPicker();
    });
    filters.classList.add("craft-filters");
    const grid = element("div", "craft-grid");

    const panel = element("div", "craft-panel");
    const tools = element("div", "craft-panel-tools");
    const finishers = element("div", "craft-finishers");
    const depth = craftButton("craft-action craft-depth", undefined, () => {
      state.expanded = !state.expanded;
      drawPanel();
    });
    const scroller = element("div", "craft-scroll");
    const tree = element("div", "craft-tree");
    tree.setAttribute("role", "group");
    tree.setAttribute("aria-label", "合成树");

    function craftIcon(src, className = "craft-icon", width = 56, height = 42) {
      const icon = image(src, className, width, height);
      if (icon) return icon;
      const fallback = symbol("equipment");
      fallback.classList.add(...className.split(" "));
      return fallback;
    }

    function select(id, fromPool = false) {
      const item = scope.items.get(id);
      if (!item) return;
      if (id !== state.id || fromPool) {
        const recipe = fromPool ? 0 : item.recipes.findIndex(candidate =>
          candidate.components.some(part => part.id === state.id));
        state.variant = Math.max(0, recipe);
      }
      state.id = id;
      if (fromPool) {
        state.filter = "all";
        state.query = input.value = "";
        drawPicker();
        const tile = grid.querySelector('[aria-pressed="true"]');
        if (tile) grid.scrollTop += tile.getBoundingClientRect().top - grid.getBoundingClientRect().top
          - (grid.clientHeight - tile.offsetHeight) / 2;
      } else {
        updatePickerSelection();
      }
      const focus = drawPanel();
      focus.focus({ preventScroll: true });
      const bounds = focus.getBoundingClientRect();
      if (fromPool) container.scrollIntoView({ block: "start", behavior: preferredScroll() });
      else if (bounds.top < 0 || bounds.bottom > window.innerHeight) {
        focus.scrollIntoView({ block: "nearest", behavior: preferredScroll() });
      }
    }

    function updatePickerSelection() {
      for (const button of grid.querySelectorAll(".craft-tile-pick")) {
        button.setAttribute("aria-pressed", String(button.dataset.item === state.id));
      }
    }

    function drawPicker() {
      const words = terms(state.query);
      const results = scope.sorted.filter(item => matches(item.search, words));
      craftFilters.forEach(([role, label], index) => {
        const count = role === "all" ? results.length : results.filter(item => item.role === role).length;
        const filter = filters.children[index];
        filter.setAttribute("aria-pressed", String(role === state.filter));
        filter.replaceChildren(label, element("span", "craft-filter-count", String(count)));
      });
      const tiles = results.filter(item => state.filter === "all" || item.role === state.filter).map(item => {
        const tile = craftButton("craft-tile-pick", undefined, () => select(item.id));
        tile.dataset.role = item.role;
        tile.dataset.item = item.id;
        tile.title = item.title + " · 可合成本英雄成品 " + item.finisherCount + " 件";
        tile.setAttribute("aria-label", tile.title + " · " + craftGold(item.price));
        tile.append(craftIcon(item.icon), element("span", "craft-price", item.price == null ? "—" : gold.format(item.price)));
        return tile;
      });
      grid.replaceChildren(...tiles);
      if (!tiles.length) grid.append(element("p", "craft-muted", "没有匹配的物品。"));
      grid.scrollTop = 0;
      updatePickerSelection();
    }

    function treeItem(item, quantity = 1) {
      const button = craftButton("craft-node", undefined, () => select(item.id));
      button.dataset.role = item.role;
      const price = element("span", "craft-price", craftGold(item.price));
      if (quantity > 1) price.append(element("span", "craft-quantity", " ×" + quantity));
      button.append(craftIcon(item.icon), element("span", "craft-node-name", item.title), price);
      return button;
    }

    function treeBranches(recipe, path) {
      const branches = element("div", "craft-branches");
      branches.setAttribute("role", "group");
      branches.setAttribute("aria-label", "所需配件");
      for (const { id, quantity } of recipe.components) {
        const item = scope.items.get(id);
        const branch = element("div", "craft-branch");
        branch.append(treeItem(item, quantity));
        if (state.expanded && item.recipes.length && !path.includes(id)) {
          branch.append(treeBranches(item.recipes[0], [...path, id]));
        }
        branches.append(branch);
      }
      if (recipe.scrollCost > 0) {
        const branch = element("div", "craft-branch");
        const scroll = element("div", "craft-node craft-scroll-node");
        scroll.append(craftIcon(crafting.recipeIcon), element("span", "craft-node-name", "卷轴"),
          element("span", "craft-price", craftGold(recipe.scrollCost)));
        branch.append(scroll);
        branches.append(branch);
      }
      return branches;
    }

    function drawPanel() {
      const item = scope.items.get(state.id);
      const recipe = item.recipes[state.variant];
      const parents = item.parents.length ? element("div", "craft-parents") :
        element("p", "craft-muted", "本英雄池顶级成品");
      if (item.parents.length) {
        parents.setAttribute("role", "group");
        parents.setAttribute("aria-label", "可直接合成");
        for (const parent of item.parents) {
          const branch = element("div", "craft-parent");
          branch.append(treeItem(parent));
          parents.append(branch);
        }
      }

      finishers.hidden = !item.finishers.length;
      finishers.replaceChildren();
      if (item.finishers.length) {
        finishers.append(element("span", "craft-muted", "最终可合："));
        for (const target of item.finishers) {
          const button = craftButton("craft-finisher", undefined, () => select(target.id));
          button.dataset.role = target.role;
          button.append(craftIcon(target.icon, "craft-icon", 28, 21), target.title);
          finishers.append(button);
        }
      }

      const focusRow = element("div", "craft-focus-row");
      const focus = element("div", "craft-focus");
      focus.dataset.role = item.role;
      focus.tabIndex = -1;
      const copy = element("div", "craft-focus-copy");
      const meta = element("div", "craft-focus-meta");
      meta.append(element("span", "craft-price", craftGold(item.price)),
        element("span", "craft-role", craftShortRoles[item.role]));
      copy.append(element("h3", "", item.title), meta);
      focus.append(craftIcon(item.icon, "craft-icon craft-focus-icon", 80, 60), copy);
      focusRow.append(focus);
      if (item.recipes.length > 1) {
        const variants = chips(item.recipes.map((_, index) => [index, "配方 " + (index + 1)]),
          state.variant, "合成配方", index => {
            state.variant = index;
            drawPanel();
            tree.querySelector('.craft-variants [aria-pressed="true"]').focus({ preventScroll: true });
          });
        variants.classList.add("craft-variants");
        focusRow.append(variants);
      }

      depth.textContent = state.expanded ? "仅看一级" : "展开底层";
      depth.setAttribute("aria-pressed", String(state.expanded));
      tree.replaceChildren(parents, focusRow, recipe ? treeBranches(recipe, [item.id]) :
        element("p", "craft-muted", "直接购买"));
      requestAnimationFrame(() => {
        scroller.scrollLeft = (scroller.scrollWidth - scroller.clientWidth) / 2;
      });
      return focus;
    }

    input.addEventListener("input", () => {
      state.query = input.value;
      drawPicker();
    });
    controls.append(filters, input);
    picker.append(controls, grid);
    tools.append(finishers, depth);
    scroller.append(tree);
    panel.append(tools, scroller);
    layout.append(picker, panel);
    container.append(layout);
    drawPicker();
    drawPanel();
    return { container, showItem: id => select(id, true) };
  }

  function poolSelection(pool, entryId, createPanel) {
    const slot = element("div", "pool-panel-slot");
    slot.id = pool.id + "-details";
    let selected = entryId ?? "";

    function render(reveal = false) {
      let active;
      for (const tile of pool.querySelectorAll(".pool-tile")) {
        const pressed = tile.dataset.entry === selected;
        tile.setAttribute("aria-pressed", String(pressed));
        if (pressed) active = tile;
      }
      slot.replaceChildren();
      slot.hidden = !active;
      if (!active) {
        pool.append(slot);
        return;
      }

      active.parentElement.after(slot);
      const close = element("button", "panel-close", "关闭 ×");
      close.type = "button";
      close.addEventListener("click", () => {
        selected = "";
        render();
        active.focus();
      });
      const panel = createPanel(selected, close);
      slot.append(panel);
      if (reveal && panel.getBoundingClientRect().top > window.innerHeight - 120) {
        panel.scrollIntoView({ block: "start", behavior: preferredScroll() });
      }
    }

    return {
      slotId: slot.id,
      render,
      toggle(id) {
        selected = selected === id ? "" : id;
        render(true);
      }
    };
  }

  function renderAntiquePool(hero, entry, showCrafting) {
    const pool = section("antiques", "古董池", hero.antiques.length + " 件");
    const results = element("div");
    const selection = poolSelection(pool, entry?.id, (id, close) => antiqueCard(byId.get(id), hero, close, showCrafting));
    pool.append(results);
    poolDensity(pool, "antique", () => {
      const density = pool.dataset.density;
      if (!hero.antiques.length) {
        results.replaceChildren(element("p", "empty", "此英雄没有古董池条目。"));
      } else if (density === "detailed") {
        const grid = element("div", "card-grid antique-grid");
        grid.append(...hero.antiques.map(record => antiqueCard(record, hero, undefined, showCrafting)));
        results.replaceChildren(grid);
      } else {
        results.replaceChildren(poolTileGrid(hero.antiques, "antique", density, selection));
      }
      selection.render();
    });
    return pool;
  }

  function renderEquipmentPool(hero, entry, showCrafting) {
    const pool = section("equipment", "装备池", hero.equipment.length + " 件");
    if (!hero.equipment.length) {
      pool.append(element("p", "empty", "此英雄没有装备池条目。"));
      return pool;
    }
    const results = element("div");
    const selection = poolSelection(pool, entry?.id, (id, close) => equipmentCard(equipmentById.get(id), hero, close, showCrafting));
    pool.append(results);
    poolDensity(pool, "equipment", () => {
      results.replaceChildren(poolTileGrid(hero.equipment, "equipment", pool.dataset.density, selection));
      selection.render();
    });
    return pool;
  }

  function renderRelicPool(hero, entry) {
    const pool = section("relics", "纪念品池", hero.relics.length + " 件");
    const results = element("div");
    const selection = poolSelection(pool, entry?.id, (id, close) => {
      const member = hero.relics.find(item => item.record.id === id);
      return relicCard(member, hero, close);
    });
    let filter = "";
    function renderGroup() {
      results.replaceChildren();
      for (const [key, label] of relicTabs) {
        if (filter && filter !== key) continue;
        const members = hero.relics.filter(item => item.pool === key);
        if (!members.length) continue;
        const group = element("section", "relic-group");
        group.append(element("h3", "", label + " · " + members.length + " 件"));
        if (pool.dataset.density === "icons") {
          group.append(poolTileGrid(members.map(item => item.record), "relic", "icons", selection));
        } else {
          const grid = element("div", "card-grid relic-grid");
          grid.append(...members.map(item => relicCard(item, hero)));
          group.append(grid);
        }
        results.append(group);
      }
      if (!results.children.length) results.append(element("p", "empty", "此分组没有纪念品。"));
      selection.render();
    }
    pool.append(chips([["", "全部"], ["exclusive", "仅专属"], ...relicTabs.slice(1)],
      "", "纪念品池分组", value => {
        filter = value;
        renderGroup();
      }), results);
    poolDensity(pool, "relic", renderGroup);
    return pool;
  }

  function skillsOf(record) {
    return (record.target ?? "").split(/\s*\/\s*/).filter(Boolean);
  }

  function affixSection(hero, entry, selectedRelic) {
    const pool = section("affixes", "强化词条");
    const skills = [...new Set(hero.affixes.flatMap(skillsOf))];
    const relicIds = new Set(hero.relics.map(item => item.record.id));
    const exclusiveIds = new Set(hero.relics.filter(item => item.pool === "exclusive").map(item => item.record.id));
    const souvenirs = [...new Set([...relicIds].flatMap(id => souvenirByRelic.get(id) ?? []))];
    const { wrapper: search, input } = searchField("搜索强化", "名称、效果或技能");
    const { wrapper: rarity, select: tierSelect } = selectField("稀有度",
      [["", "全部配置档"], ...tiers.map((tier, index) => [String(index), tier])]);
    const { wrapper: relicPicker, select: relicSelect } = selectField("所属纪念品", [
      ["", "全部纪念品"], ["exclusive", "仅专属纪念品"],
      ...hero.relics.map(({ record }) => [record.id, record.title])
    ], selectedRelic ?? "");
    const controls = element("div", "filter-controls");
    const count = element("p", "result-count");
    count.setAttribute("role", "status");
    const grid = element("div", "card-grid affix-grid");
    let source = entry?.category === "souvenir" || selectedRelic ? "souvenir" : "hero";
    let skill = "";
    const skillPicker = chips([["", "全部技能"], ...skills.map(name => [name, name])], "", "按技能筛选", value => {
      skill = value;
      render();
    });
    const sourcePicker = chips([
      ["hero", "英雄技能强化"], ["souvenir", "纪念品镶嵌词条"], ["global", "通用词条"]
    ], source, "词条来源", value => {
      source = value;
      render();
    });

    function render() {
      skillPicker.hidden = source !== "hero";
      relicPicker.hidden = source !== "souvenir";
      const selected = relicSelect.value;
      const words = terms(input.value);
      const tier = tierSelect.value;
      const candidates = {
        hero: hero.affixes, souvenir: souvenirs, global: universalAffixes
      }[source];
      const visible = candidates.filter(record => {
        if (!matches(searchIndex.get(record), words)) return false;
        if (tier !== "" && !record.stats?.some(stat => isTiered(stat) && stat.values[tier] !== 0)) return false;
        if (source === "hero" && skill) return skillsOf(record).includes(skill);
        if (source === "souvenir" && selected === "exclusive") {
          return record.targetKeys.some(id => exclusiveIds.has(id));
        }
        return source !== "souvenir" || !selected || record.targetKeys.includes(selected);
      });
      count.textContent = visible.length + " 条强化";
      grid.replaceChildren(...visible.map(record => {
        const matchingRelic = source === "souvenir" ? record.targetKeys.find(id =>
          selected === "exclusive" ? exclusiveIds.has(id) : selected ? id === selected : relicIds.has(id)
        ) : undefined;
        return affixCard(record, { relicId: matchingRelic, tier });
      }));
      if (!visible.length) grid.append(element("p", "empty", "没有匹配的强化词条。"));
    }

    controls.append(relicPicker, rarity, search);
    pool.append(sourcePicker, skillPicker, controls, count, grid);
    for (const select of [tierSelect, relicSelect]) select.addEventListener("change", render);
    input.addEventListener("input", render);
    render();
    return pool;
  }

  function heroSwitcher(current) {
    const nav = element("nav", "hero-switcher");
    nav.setAttribute("aria-label", "切换英雄");
    const grid = element("div", "hero-switcher-grid");
    for (const hero of heroes) {
      const choice = link(undefined, { hero: hero.key }, "hero-choice");
      choice.setAttribute("aria-label", hero.name);
      choice.title = hero.name;
      if (hero.key === current.key) choice.setAttribute("aria-current", "page");
      choice.append(portrait(hero));
      grid.append(choice);
    }
    nav.append(grid);
    return nav;
  }

  function sectionNavigation(hero, inPopover = false, hasCrafting = false) {
    const nav = element("nav", inPopover ? "hero-popover-nav" : "anchor-nav");
    nav.setAttribute("aria-label", inPopover ? "快捷导航" : "英雄详情导航");
    if (inPopover) nav.append(link("← 全部英雄", {}));
    for (const [key, label] of sectionTabs) {
      if (key !== "crafting" || hasCrafting) nav.append(link(label, { hero: hero.key, section: key }));
    }
    return nav;
  }

  function setHeroSwitcherOpen(open, restoreFocus = false) {
    const panel = document.getElementById("hero-switcher-popover");
    if (!panel || panel.hidden === !open) return false;
    const trigger = panel.previousElementSibling;
    panel.hidden = !open;
    trigger.setAttribute("aria-expanded", String(open));
    if (restoreFocus) trigger.focus({ preventScroll: true });
    return true;
  }

  function floatingHeroSwitcher(hero, hasCrafting) {
    const switcher = element("aside", "floating-switcher");
    const trigger = element("button", "hero-fab");
    trigger.type = "button";
    trigger.setAttribute("aria-label", "切换英雄 · 当前为" + hero.name);
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-controls", "hero-switcher-popover");
    const label = element("span", "hero-fab-label", "切换英雄");
    label.setAttribute("aria-hidden", "true");
    trigger.append(portrait(hero), label);

    const panel = element("div", "hero-popover");
    panel.id = "hero-switcher-popover";
    panel.hidden = true;
    panel.append(sectionNavigation(hero, true, hasCrafting), heroSwitcher(hero));
    trigger.addEventListener("click", () => setHeroSwitcherOpen(panel.hidden));
    switcher.append(trigger, panel);
    return switcher;
  }

  function renderHero(hero, entry, selectedRelic, equipmentEntry) {
    const craftingPage = renderCrafting(hero);
    const header = element("div", "hero-header");
    const identity = element("div", "hero-identity");
    const identityText = element("div");
    identityText.append(element("h1", "", hero.name),
      element("p", "", [hero.english, attributes[hero.attribute]].filter(Boolean).join(" · ")));
    identity.append(portrait(hero), identityText, poolCounts(hero, true));
    header.append(link("← 全部英雄", {}, "back-link"), identity, sectionNavigation(hero, false, Boolean(craftingPage)));
    app.append(header, floatingHeroSwitcher(hero, Boolean(craftingPage)), renderAntiquePool(hero, entry, craftingPage?.showItem));
    if (hasEquipment) app.append(renderEquipmentPool(hero, equipmentEntry, craftingPage?.showItem));
    if (craftingPage) app.append(craftingPage.container);
    app.append(renderRelicPool(hero, entry), affixSection(hero, entry, selectedRelic));
  }

  function renderGlobal(category) {
    const nav = element("nav", "chips");
    nav.setAttribute("aria-label", "通用图鉴分类");
    for (const [key, label] of globalTabs) {
      const tab = link(label, { global: key });
      if (key === category) tab.setAttribute("aria-current", "page");
      nav.append(tab);
    }
    const isAntique = category === "antique";
    const candidates = rows(category).filter(record => !isAntique || !record.heroes?.length);
    const { wrapper, input } = searchField("搜索本分类", "名称或效果");
    const grid = element("div", "card-grid " + (isAntique ? "antique-grid" : "affix-grid"));
    const count = element("p", "result-count");
    count.setAttribute("role", "status");
    function render() {
      const words = terms(input.value);
      const visible = candidates.filter(record => matches(searchIndex.get(record), words));
      count.textContent = visible.length + (isAntique ? " 件古董" : " 项");
      grid.replaceChildren(...visible.map(record => isAntique ? antiqueCard(record) : affixCard(record)));
      if (!visible.length) grid.append(element("p", "empty", "没有匹配的条目。"));
    }
    app.append(heading("通用图鉴"), nav, wrapper, count, grid);
    input.addEventListener("input", render);
    render();
  }

  const fullTalentLevel = 146;
  const calcInputMax = 200;
  const calcStorageKey = "midway.calc";
  const calcDefaults = { current: 0, target: 80, balance: 0 };
  const levelCost = level => 20 + 2 * level;
  const cumulativeCost = level => level * level + 19 * level;
  let calcValues;

  function normalizedCalcInput(value, fallback) {
    return Number.isFinite(value) ? Math.max(0, Math.min(calcInputMax, Math.trunc(value))) : fallback;
  }

  function loadCalcValues() {
    const values = { ...calcDefaults };
    try {
      const saved = JSON.parse(localStorage.getItem(calcStorageKey));
      for (const [key, fallback] of Object.entries(calcDefaults)) {
        values[key] = normalizedCalcInput(saved?.[key], fallback);
      }
    } catch {
      // Keep the defaults if storage is unavailable or contains invalid data.
    }
    return values;
  }

  function calcSvg(tag, className, attributes = {}, value) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    if (className) node.setAttribute("class", className);
    for (const [name, attribute] of Object.entries(attributes)) node.setAttribute(name, attribute);
    if (value !== undefined) node.textContent = value;
    return node;
  }

  function calcChart() {
    const panel = element("section", "calc-panel");
    const header = element("div", "calc-chart-header");
    const title = element("h2", "", "从 0 级累计所需经验 / 螺旋币");
    title.id = "calc-chart-title";
    panel.setAttribute("aria-labelledby", title.id);
    const ranges = element("div", "chips");
    ranges.setAttribute("role", "group");
    ranges.setAttribute("aria-label", "图表等级范围");
    let preferredLimit = 80;
    const rangeButtons = [[80, "0–80 级"], [fullTalentLevel, "0–146 级（全满）"]].map(([limit, label]) => {
      const button = element("button", "", label);
      button.type = "button";
      button.setAttribute("aria-pressed", String(limit === preferredLimit));
      button.addEventListener("click", () => {
        preferredLimit = limit;
        for (const [range, option] of rangeButtons) option.setAttribute("aria-pressed", String(range === limit));
        draw();
      });
      ranges.append(button);
      return [limit, button];
    });
    header.append(title, ranges);

    const plot = element("div", "calc-plot");
    const svg = calcSvg("svg", "calc-svg", { role: "img", "aria-labelledby": title.id });
    const base = calcSvg("g");
    const hover = calcSvg("g", "", { visibility: "hidden", "aria-hidden": "true" });
    const guide = calcSvg("line", "calc-guide");
    const hoverPoint = calcSvg("circle", "calc-hover-point", { r: 4 });
    hover.append(guide, hoverPoint);
    svg.append(base, hover);
    const tooltip = element("div", "calc-tooltip");
    tooltip.hidden = true;
    const tooltipLevel = element("strong");
    const tooltipTotal = element("span");
    const tooltipNext = element("span");
    tooltip.append(tooltipLevel, tooltipTotal, tooltipNext);
    plot.append(svg, tooltip);
    panel.append(header, plot);

    let width = 0;
    let height = 0;
    let current;
    let target;
    let graph;

    function clearHover() {
      hover.setAttribute("visibility", "hidden");
      tooltip.hidden = true;
    }

    function draw() {
      if (!width || !height || current === undefined) return;
      clearHover();
      svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
      const left = 54;
      const right = width - 22;
      const top = 24;
      const bottom = height - 45;
      const maxLevel = Math.max(preferredLimit, current, target);
      const maxCost = cumulativeCost(maxLevel);
      const costStep = maxCost <= 10000 ? 2000 : maxCost <= 25000 ? 5000 : 10000;
      const ceiling = Math.ceil(maxCost / costStep) * costStep;
      const x = level => left + level / maxLevel * (right - left);
      const y = cost => bottom - cost / ceiling * (bottom - top);
      graph = { left, right, top, bottom, maxLevel, x, y };

      const layers = document.createDocumentFragment();
      for (let cost = 0; cost <= ceiling; cost += costStep) {
        const tickY = y(cost);
        layers.append(calcSvg("line", "calc-grid", { x1: left, y1: tickY, x2: right, y2: tickY }),
          calcSvg("text", "calc-tick", { x: left - 8, y: tickY + 4, "text-anchor": "end" }, gold.format(cost)));
      }
      const levelStep = maxLevel <= 80 ? 20 : maxLevel <= 160 ? 30 : 40;
      const ticks = [];
      for (let level = 0; level <= maxLevel - levelStep / 2; level += levelStep) ticks.push(level);
      ticks.push(maxLevel);
      for (const level of ticks) {
        const tickX = x(level);
        layers.append(calcSvg("line", "calc-grid", { x1: tickX, y1: top, x2: tickX, y2: bottom }),
          calcSvg("text", "calc-tick", { x: tickX, y: bottom + 18, "text-anchor": "middle" }, level));
      }
      layers.append(calcSvg("line", "calc-axis", { x1: left, y1: top, x2: left, y2: bottom }),
        calcSvg("line", "calc-axis", { x1: left, y1: bottom, x2: right, y2: bottom }),
        calcSvg("text", "calc-tick", { x: (left + right) / 2, y: height - 8, "text-anchor": "middle" }, "等级 L"));

      function curvePath(start, end) {
        const startY = y(cumulativeCost(start));
        const endY = y(cumulativeCost(end));
        const middle = (start + end) / 2;
        // Match the midpoint of F(L) with the quadratic Bézier's midpoint.
        const controlY = 2 * y(cumulativeCost(middle)) - (startY + endY) / 2;
        return `M ${x(start)} ${startY} Q ${x(middle)} ${controlY} ${x(end)} ${endY}`;
      }

      if (target > current) {
        const d = `${curvePath(current, target)} L ${x(target)} ${bottom} H ${x(current)} Z`;
        layers.append(calcSvg("path", "calc-range", { d }));
      }
      layers.append(calcSvg("path", "calc-curve", { d: curvePath(0, maxLevel) }));

      const labelWidth = 130;
      function marker(kind, level, label, labelY) {
        const markerX = x(level);
        const anchor = markerX < left + labelWidth / 2 ? "start"
          : markerX > right - labelWidth / 2 ? "end" : "middle";
        const labelX = markerX + (anchor === "start" ? 8 : anchor === "end" ? -8 : 0);
        const group = calcSvg("g", "calc-marker-" + kind);
        group.append(calcSvg("circle", "", { cx: markerX, cy: y(cumulativeCost(level)), r: 4.5 }),
          calcSvg("text", "", { x: labelX, y: labelY, "text-anchor": anchor }, `${label} ${level} 级`));
        layers.append(group);
      }

      const currentLabelY = y(cumulativeCost(current)) - 11;
      const targetY = y(cumulativeCost(target));
      if (current === target) {
        marker("target", target, "当前及目标", currentLabelY);
      } else {
        let targetLabelY = targetY + 19 <= bottom ? targetY + 19 : targetY - 11;
        if (Math.abs(x(current) - x(target)) < labelWidth && Math.abs(currentLabelY - targetLabelY) < 18) {
          targetLabelY = currentLabelY + 18 <= bottom ? currentLabelY + 18 : currentLabelY - 18;
        }
        marker("current", current, "当前", currentLabelY);
        marker("target", target, "目标", targetLabelY);
      }
      base.replaceChildren(layers);
    }

    function trackPointer(event) {
      if (!graph) return;
      const bounds = svg.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right ||
          event.clientY < bounds.top || event.clientY > bounds.bottom) {
        clearHover();
        return;
      }
      const { left, right, top, bottom, maxLevel, x, y } = graph;
      const pointerX = (event.clientX - bounds.left) / bounds.width * width;
      const progress = Math.max(0, Math.min(1, (pointerX - left) / (right - left)));
      const level = Math.round(progress * maxLevel);
      const pointX = x(level);
      guide.setAttribute("x1", pointX);
      guide.setAttribute("x2", pointX);
      guide.setAttribute("y1", top);
      guide.setAttribute("y2", bottom);
      hoverPoint.setAttribute("cx", pointX);
      hoverPoint.setAttribute("cy", y(cumulativeCost(level)));
      hover.setAttribute("visibility", "visible");
      tooltip.dataset.side = pointX <= width / 2 ? "right" : "left";
      tooltipLevel.textContent = `${level} 级`;
      tooltipTotal.textContent = `从 0 累计需 ${gold.format(cumulativeCost(level))}`;
      tooltipNext.textContent = `升 ${level}→${level + 1} 需 ${gold.format(levelCost(level))}`;
      tooltip.hidden = false;
    }

    svg.addEventListener("pointermove", trackPointer);
    svg.addEventListener("pointerdown", trackPointer);
    svg.addEventListener("pointerleave", clearHover);
    svg.addEventListener("pointercancel", clearHover);
    svg.addEventListener("pointerup", event => {
      if (event.pointerType === "touch") clearHover();
    });
    const observer = new ResizeObserver(([entry]) => {
      width = entry.contentRect.width;
      height = entry.contentRect.height;
      draw();
    });
    observer.observe(plot);
    return {
      panel,
      update(nextCurrent, nextTarget) {
        if (nextCurrent === current && nextTarget === target) return;
        current = nextCurrent;
        target = nextTarget;
        draw();
      },
      dispose: () => observer.disconnect()
    };
  }

  function calcMilestones() {
    const panel = element("section", "calc-panel");
    const title = element("h2", "", "里程碑速查");
    title.id = "calc-milestones-title";
    panel.setAttribute("aria-labelledby", title.id);
    const wrap = element("div", "stat-wrap");
    const table = element("table", "stat-table calc-table");
    table.setAttribute("aria-labelledby", title.id);
    const head = table.createTHead().insertRow();
    for (const label of ["等级", "单级花费", "从 0 累计", "从当前等级还需"]) {
      const cell = element("th", "", label);
      cell.scope = "col";
      head.append(cell);
    }
    const body = table.createTBody();
    const milestones = [20, 40, 60, 80, 100, fullTalentLevel].map(level => {
      const row = body.insertRow();
      const titleCell = element("th", "", `${level} 级`);
      titleCell.scope = "row";
      const remaining = element("td");
      row.append(titleCell, element("td", "", gold.format(levelCost(level - 1))),
        element("td", "", gold.format(cumulativeCost(level))), remaining);
      return [level, remaining];
    });
    wrap.append(table);
    panel.append(title, wrap);
    return {
      panel,
      update(current) {
        const total = cumulativeCost(current);
        for (const [level, remaining] of milestones) {
          const reached = current >= level;
          remaining.textContent = reached ? "已达成" : gold.format(cumulativeCost(level) - total);
          remaining.classList.toggle("calc-achieved", reached);
        }
      }
    };
  }

  function renderCalc() {
    calcValues ??= loadCalcValues();
    const page = element("div", "calc-page");
    const controls = element("section", "calc-panel");
    controls.setAttribute("aria-label", "升级花费计算");
    const fields = element("div", "calc-inputs");
    const actions = element("div", "calc-actions chips");
    actions.setAttribute("role", "group");
    actions.setAttribute("aria-label", "快捷目标等级");
    const metrics = element("dl", "calc-metrics");
    const formula = element("p", "calc-formula", "单级花费 f(L) = 20 + 2L · 从 0 累计 F(L) = L² + 19L");
    const note = element("p", "calc-note", "8 条天赋共 64 个节点，点满需 146 点。组队结算每多 1 名队友 +5% 加成。");

    function metric(label, description) {
      const card = element("div", "calc-metric");
      const value = element("strong", "calc-metric-value");
      const content = element("dd");
      content.append(value);
      if (description) content.append(description);
      card.append(element("dt", "", label), content);
      metrics.append(card);
      return value;
    }

    const levels = element("p", "calc-metric-note");
    const upgrade = metric("升级所需", levels);
    const deficit = metric("净缺口");
    const price = metric("下级单价 / 末级单价");
    const total = metric("从 0 级累计至目标");
    const chart = calcChart();
    const milestones = calcMilestones();

    function refresh() {
      const { current, target, balance } = calcValues;
      const steps = Math.max(0, target - current);
      const required = Math.max(0, cumulativeCost(target) - cumulativeCost(current));
      upgrade.textContent = gold.format(required);
      levels.textContent = steps ? `升 ${steps} 级` : "升 0 级 · 已达到目标等级";
      deficit.textContent = gold.format(Math.max(0, required - balance));
      price.textContent = `${gold.format(levelCost(current))} / ${target > 0 ? gold.format(levelCost(target - 1)) : "—"}`;
      total.textContent = gold.format(cumulativeCost(target));
      chart.update(current, target);
      milestones.update(current);
    }

    function setValue(key, value) {
      if (calcValues[key] === value) return;
      calcValues[key] = value;
      try {
        localStorage.setItem(calcStorageKey, JSON.stringify(calcValues));
      } catch {
        // Keep the inputs in memory if storage is disabled, including on file URLs.
      }
      refresh();
    }

    const inputs = {};
    for (const [key, caption] of [["current", "当前等级"], ["target", "目标等级"], ["balance", "当前已有（可选）"]]) {
      const label = element("label", "calc-field");
      const input = element("input");
      input.type = "number";
      input.min = "0";
      input.max = String(calcInputMax);
      input.step = "1";
      input.inputMode = "numeric";
      input.value = calcValues[key];
      inputs[key] = input;
      function updateInput(commit) {
        if (!commit && input.validity.badInput) return;
        const value = normalizedCalcInput(input.valueAsNumber, calcDefaults[key]);
        if (commit) input.value = value;
        setValue(key, value);
      }
      input.addEventListener("input", () => updateInput(false));
      input.addEventListener("change", () => updateInput(true));
      input.addEventListener("blur", () => updateInput(true));
      label.append(element("span", "", caption), input);
      fields.append(label);
    }
    const presets = [[40, "40 级（成就）"], [60, "60 级"], [80, "80 级（成就）"],
      [fullTalentLevel, "146 级（全天赋满点）"]];
    for (const [level, label] of presets) {
      const button = element("button", "", label);
      button.type = "button";
      button.addEventListener("click", () => {
        inputs.target.value = level;
        setValue("target", level);
      });
      actions.append(button);
    }

    controls.append(fields, actions, metrics, formula, note);
    const pageHeading = heading("升级计算器");
    const planner = window.MIDWAY_PLANNER?.create(catalog);
    page.append(pageHeading, controls);
    if (planner) {
      const jump = element("button", "planner-button planner-jump", "前往祝福配点 ↓");
      jump.type = "button";
      jump.addEventListener("click", () => {
        planner.querySelector("h2").focus({ preventScroll: true });
        planner.scrollIntoView({ block: "start", behavior: preferredScroll() });
      });
      pageHeading.append(jump);
      page.append(planner);
    }
    page.append(chart.panel, milestones.panel);
    app.append(page);
    refresh();
    return chart.dispose;
  }

  // Hash routes work the same on disk and on a static host.
  let view = "";
  let disposeCalc;
  function renderRoute() {
    const params = new URLSearchParams(location.hash.slice(1));
    const calc = params.has("calc");
    const hero = calc ? undefined : heroesByKey.get(params.get("hero"));
    const global = calc ? undefined : globalTabs.find(([key]) => key === params.get("global"))?.[0];
    const relic = hero?.relics.find(item => item.record.id === params.get("relic"))?.record.id;
    const sectionId = sectionTabs.find(([key]) => key === params.get("section"))?.[0];
    const entryId = calc ? null : params.get("entry");
    const entry = sectionId === "equipment" ? undefined : byId.get(entryId);
    const equipmentEntry = !entry ? hero?.equipment.find(item => item.id === entryId) : undefined;
    const equipmentCardId = equipmentEntry && "equipment-entry-" + equipmentEntry.id;
    const nextView = JSON.stringify([hero?.key, global, calc, entry?.id, relic, equipmentEntry?.id]);
    const changed = view !== nextView || (equipmentCardId && !document.getElementById(equipmentCardId));
    if (changed) {
      view = nextView;
      disposeCalc?.();
      disposeCalc = undefined;
      app.replaceChildren();
      if (hero) renderHero(hero, entry, relic, equipmentEntry);
      else if (global) renderGlobal(global);
      else if (calc) disposeCalc = renderCalc();
      else renderDirectory();
      for (const [id, current] of [["heroes-nav", !calc && (!global || hero)],
        ["global-nav", global && !hero], ["calc-nav", calc]]) {
        const nav = document.getElementById(id);
        if (current) nav.setAttribute("aria-current", "page");
        else nav.removeAttribute("aria-current");
      }
      const pageTitle = hero?.name ?? (calc ? "升级计算器" : global ? "通用图鉴" : "");
      document.title = pageTitle ? pageTitle + " · " + siteTitle : siteTitle;
    }
    const card = document.getElementById(equipmentCardId ?? (entry ? "entry-" + entry.id : ""));
    const target = card || (hero && sectionId && document.getElementById(sectionId));
    if (card) {
      const details = card.matches("details") ? card : card.querySelector(":scope > .card-disclosure:last-child");
      if (details) details.open = true;
    }
    if (changed || target) {
      const focus = target || app.querySelector("h1");
      if (focus) {
        focus.tabIndex = -1;
        focus.focus({ preventScroll: true });
      }
    }
    requestAnimationFrame(() => {
      if (target?.isConnected) {
        const behavior = card?.classList.contains("pool-panel") ? preferredScroll() : "auto";
        target.scrollIntoView({ block: "start", behavior });
      }
      else window.scrollTo(0, 0);
    });
  }

  document.getElementById("snapshot").textContent = ["客户端快照", catalog.version, catalog.date].filter(Boolean).join(" · ");
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  window.addEventListener("hashchange", renderRoute);
  document.addEventListener("click", event => {
    const anchor = event.target.closest("a[data-route]");
    if (anchor || !event.target.closest(".floating-switcher")) setHeroSwitcherOpen(false);
    if (anchor && anchor.hash === location.hash && !event.ctrlKey && !event.metaKey
        && !event.shiftKey && !event.altKey && event.button === 0) {
      event.preventDefault();
      renderRoute();
    }
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && setHeroSwitcherOpen(false, true)) event.preventDefault();
  });
  renderRoute();
})();
