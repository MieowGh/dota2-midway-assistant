"use strict";
const dataset=window.MIDWAY;
const artwork=window.MIDWAY_ART;
const records=dataset.records;
const tiers=["普通","罕见","稀有","传说"];
const colors={antique:["✦","#ffd798"],relic:["✧","#ffc695"],hero:["✦","#ffbd80"],souvenir:["◆","#d4adff"],item:["✚","#96d6ff"],event:["✧","#f3a8c6"],eldritch:["◈","#eab0fd"],blessing:["✸","#9ae5ad"],tarot:["◐","#ffd68c"]};
const $=id=>document.getElementById(id);
const q=$("q"), heroSelect=$("hero-select"), tierSelect=$("tier-select");
const params=new URLSearchParams(location.search);
const categoryKeys=Object.keys(dataset.categories);
let category=categoryKeys.includes(params.get("category"))?params.get("category"):"";
let page=0;
const pageSize=24;
const idMap=new Map(records.map(record=>[record.id,record]));
const relics=records.filter(record=>record.category==="relic");
const antiques=records.filter(record=>record.category==="antique");
const gold=new Intl.NumberFormat("zh-CN");
const byHero=new Map();
for(const relic of relics){
  for(const h of relic.heroes){
    if(!byHero.has(h.key))byHero.set(h.key,{name:h.name,items:[]});
    byHero.get(h.key).items.push({record:relic,pool:h.pool});
  }
}
const searchIndex=new Map(records.map(r=>[r.id,[r.title,r.english,r.target,r.targetEnglish,r.targetKeys?.join(" "),r.hero,r.heroName,r.heroes?.map(h=>h.key+" "+h.name).join(" "),r.eventNpc,r.description,r.id,r.availability,r.relatedSkill?.text,r.recipes?.flatMap(rule=>rule.components.map(part=>part.name+" "+part.english+" "+part.id)).join(" "),...r.stats.map(s=>s.label+" "+s.key)].filter(Boolean).join(" ").toLowerCase()]));
const collator=new Intl.Collator("zh-CN");
const sortedHeroes=[...new Map(records.filter(r=>r.category==="hero").map(r=>[r.hero,r.heroName])).entries()].sort((a,b)=>collator.compare(a[1],b[1]));
const relicHeroes=[...byHero].sort((a,b)=>collator.compare(a[1].name,b[1].name));
function populateHeroes(){
  const choices=["relic","antique"].includes(category)?relicHeroes.map(([key,h])=>[key,h.name]):sortedHeroes;
  const chosen=heroSelect.value;
  heroSelect.replaceChildren(new Option("全部英雄",""));
  for(const [key,label] of choices)heroSelect.add(new Option(label,key));
  if(choices.some(([key])=>key===chosen))heroSelect.value=chosen;
}
populateHeroes();
const keys=["",...categoryKeys];
for(const key of keys){
  const btn=make("button","",key?dataset.categories[key]:"全部");
  const count=key?records.filter(r=>r.category===key).length:records.length;
  btn.append(make("span","category-count",count));
  btn.type="button";
  btn.dataset.type=key;
  btn.addEventListener("click",()=>{category=key;if(key&&!["hero","relic","antique"].includes(key))heroSelect.value="";resetResults();});
  $("categories").append(btn);
}
q.value=params.get("q")??"";
heroSelect.value=params.get("hero")??"";
tierSelect.value=/^[0-3]$/.test(params.get("tier")??"")?params.get("tier"):"";
$("aug-count").textContent=dataset.affixCount;
$("blessing-count").textContent=records.filter(r=>r.category==="blessing").length;
$("tarot-count").textContent=records.filter(r=>r.category==="tarot").length;
$("mirror").href=dataset.mirror;
$("relic-count").textContent=relics.length;
$("antique-count").textContent=antiques.length;
$("client-version").textContent=dataset.version;

function make(tag,className,value){
  const node=document.createElement(tag);
  if(className)node.className=className;
  if(value!==undefined)node.textContent=value;
  return node;
}

function filterRecords(){
  const terms=q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const tier=tierSelect.value;
  return records.filter(r=>(!category||r.category===category)
    && (!heroSelect.value||(r.heroes?r.heroes.some(h=>h.key===heroSelect.value):r.hero===heroSelect.value))
    && (tier===""||r.stats.some(s=>s.values.length===4&&s.values[Number(tier)]!==0))
    && terms.every(term=>searchIndex.get(r.id).includes(term)));
}

function updateUrl(){
  const query=new URLSearchParams();
  if(q.value.trim())query.set("q",q.value.trim());
  if(category)query.set("category",category);
  if(heroSelect.value)query.set("hero",heroSelect.value);
  if(tierSelect.value!=="")query.set("tier",tierSelect.value);
  const queryString=query.toString();
  if(location.protocol!=="file:")history.replaceState(null,"",location.pathname+(queryString?"?"+queryString:"")+location.hash);
}

function table(stats){
  if(!stats.length)return null;
  const output=make("table","stat-table");
  const header=output.createTHead().insertRow();
  header.append(make("th","","效果"));
  const columnIds=tierSelect.value===""?[0,1,2,3]:[Number(tierSelect.value)];
  const hasTiers=stats.some(s=>s.values.length===4);
  const hasPer=stats.some(s=>typeof s.perRarity==="number");
  if(hasTiers){
    for(const col of columnIds)header.append(make("th","tier"+col,tiers[col]));
  }else{
    header.append(make("th","",hasPer?"基础配置":"固定值"));
    if(hasPer)header.append(make("th","","每档增量"));
  }
  const body=output.createTBody();
  const fmt=(n,unit)=>String(n)+(unit??"");
  for(const stat of stats){
    const row=body.insertRow();
    const label=make("th","",stat.label);
    label.scope="row";
    label.title=stat.key;
    row.append(label);
    if(hasTiers){
      for(const col of columnIds){
        const n=stat.values.length===4?stat.values[col]:stat.values[0];
        row.append(make("td",n===0?"zero":"",fmt(n,stat.unit)));
      }
    }else{
      row.append(make("td","",fmt(stat.values[0],stat.unit)));
      if(hasPer)row.append(make("td","",typeof stat.perRarity==="number"?fmt(stat.perRarity,stat.unit):"—"));
    }
  }
  return output;
}

function picture(source,className,width,height){
  const img=make("img",className);
  img.src=source;
  img.alt="";
  img.width=width;
  img.height=height;
  img.loading="lazy";
  img.decoding="async";
  return img;
}

function entryImage(record){
  if(record.category==="antique")return picture(artwork.antiqueItems[record.id],"entry-image item-icon",56,56);
  const relicId=record.category==="relic"?record.id:record.targetKeys?.[0];
  const item=artwork.relics[relicId];
  if(item)return picture(item,"entry-image item-icon",56,56);
  const hero=record.category==="hero"?artwork.heroes[record.hero]:undefined;
  if(hero)return picture(hero,"entry-image entry-portrait",55,33);
  const symbol=make("span","entry-symbol",colors[record.category][0]);
  symbol.setAttribute("aria-hidden","true");
  return symbol;
}

function card(r){
  if(r.category==="antique")return antiqueCard(r);
  const isRelic=r.category==="relic";
  const entry=make("details","entry");
  entry.id=r.id;
  entry.style.setProperty("--accent",colors[r.category][1]);
  const summary=make("summary");
  summary.append(entryImage(r));
  const main=make("div","entry-main");
  main.append(make("span","entry-tag",[isRelic?(r.exclusive?r.heroName+"专属":r.heroes.length+" 名英雄共享"):dataset.categories[r.category],isRelic?"":r.heroName||r.eventNpc||r.blessing?.branch,r.availability].filter(Boolean).join(" · ")));
  main.append(make("b","",r.target&&["hero","souvenir"].includes(r.category)?r.target+" · "+r.title:r.title));
  if(r.blessing)main.append(make("span","entry-preview",r.description+" · "+r.blessing.cost+" 升级点"));
  else if(isRelic||r.category==="tarot"||r.category==="event")main.append(make("span",isRelic?"entry-preview relic-preview":"entry-preview",r.description));
  else if(r.stats.length){
    const s=r.stats[0];
    const values=tierSelect.value!==""&&s.values.length===4?[s.values[Number(tierSelect.value)]]:s.values;
    main.append(make("span","entry-preview",s.label+"  "+values.join(" / ")+(s.unit??"")));
  }
  const plus=make("span","disclose","+");plus.setAttribute("aria-hidden","true");
  summary.append(main,plus);
  const details=make("div","entry-body");
  if(isRelic){
    for(const paragraph of r.paragraphs)details.append(make("p","relic-effect",paragraph));
    appendRelicDetails(details,r);
  }else if(r.description)details.append(make("p","",r.description));
  if(r.targetEnglish||r.english)details.append(make("p","",[r.targetEnglish,r.english].filter(Boolean).join(" · ")));
  if(r.blessing)details.append(make("p","","节点 "+r.blessing.node+" · "+r.blessing.cost+" 升级点"+(r.blessing.start?" · 起始节点":"")));
  if(!isRelic&&r.targets){
    for(const target of r.targets){details.append(make("p","",target.label)); const t=table(target.stats);if(t)details.append(t);}
  }else if(!isRelic){
    const t=table(r.stats);
    if(t)details.append(t);
  }
  details.append(make("code","internal",r.id));
  details.append(make("p","",r.source));
  const direct=make("a","","打开该条目的独立链接");
  direct.href=(isRelic?"?category=relic&entry=":"?entry=")+encodeURIComponent(r.id)+"#"+r.id;
  details.append(direct);
  entry.append(summary,details);
  return entry;
}

function antiqueStat(stat){
  return stat.values.map(value=>(stat.plus&&value>0?"+":"")+value+(stat.unit?stat.unit==="%"?"%":" "+stat.unit:"")).join(" / ");
}
function antiqueStats(stats){
  const dl=make("dl","antique-stats");
  for(const stat of stats){
    const label=make("dt","",stat.label);
    dl.append(label,make("dd","",antiqueStat(stat)));
  }
  return dl;
}
function antiqueRecipe(recipe){
  const row=make("li","antique-route");
  const ingredients=make("ul","antique-ingredients");
  for(const part of recipe.components){
    const token=make("li","antique-component");
    const image=artwork.antiqueItems[part.id];
    if(image)token.append(picture(image,"component-icon",35,26));
    const title=part.name+(part.quantity>1?" × "+part.quantity:"");
    if(part.antique){
      const link=make("a","",title);
      link.href="?category=antique&entry="+encodeURIComponent(part.id)+"#"+part.id;
      token.append(link);
    }else token.append(make("span","",title));
    ingredients.append(token);
  }
  row.append(ingredients,make("span","recipe-scroll","卷轴 "+gold.format(recipe.scrollCost)+" 金"));
  if(recipe.obsolete)row.append(make("span","recipe-disabled","停用配方"));
  return row;
}
function recipeSummary(record){
  if(record.obsolete)return "停用";
  if(!record.recipes.length)return "客户端未列配方";
  if(record.recipes.length>1)return record.recipes.length+" 条合成路线";
  const [recipe]=record.recipes;
  return recipe.components.map(c=>c.name+(c.quantity>1?" × "+c.quantity:"")).join(" + ");
}
function antiqueCard(r){
  const entry=make("details","entry antique-entry");
  entry.id=r.id;
  entry.style.setProperty("--accent",colors.antique[1]);
  const summary=make("summary");
  const main=make("div","entry-main");
  const scope=r.obsolete?"已停用":r.heroes.length?r.heroes.length+" 名英雄的古董池":"其他古董";
  const tag=[scope,r.price>0?"成品标价 "+gold.format(r.price)+" 金":""].filter(Boolean).join(" · ");
  main.append(make("span","entry-tag",tag),make("b","",r.title),make("span","antique-card-recipe",recipeSummary(r)));
  const preview=r.stats.slice(0,3).map(s=>antiqueStat(s)+" "+s.label).join(" · ");
  if(preview)main.append(make("span","entry-preview antique-card-stats",preview));
  const plus=make("span","disclose","+");
  plus.setAttribute("aria-hidden","true");
  summary.append(entryImage(r),main,plus);

  const body=make("div","entry-body antique-body");
  const layout=make("div","antique-detail-layout");
  if(r.stats.length||r.effects.length){
    const details=make("section","antique-properties");
    details.append(make("h4","","属性与效果"));
    if(r.stats.length)details.append(antiqueStats(r.stats));
    for(const line of r.effects)details.append(make("p","antique-effect",line));
    layout.append(details);
  }
  const craft=make("section","antique-crafting");
  craft.append(make("h4","","合成配方"));
  if(r.recipes.length){
    const variants=make("ol","antique-recipes");
    for(const rule of r.recipes)variants.append(antiqueRecipe(rule));
    craft.append(variants);
  }else craft.append(make("p","antique-source","客户端配置未列合成配方。"));
  layout.append(craft);
  body.append(layout);
  if(r.heroes.length){
    const owners=make("details","relic-extra");
    owners.append(make("summary","","查看英雄池名单"));
    const list=make("div","relic-owner-links");
    for(const h of [...r.heroes].sort((a,b)=>collator.compare(a.name,b.name))){
      const link=make("a","",h.name);
      link.href="?category=antique&hero="+encodeURIComponent(h.key)+"#catalog";
      list.append(link);
    }
    owners.append(list);
    body.append(owners);
  }
  if(r.extraStats.length){
    const extras=make("details","relic-extra");
    extras.append(make("summary","","查看其他配置数值"),antiqueStats(r.extraStats));
    body.append(extras);
  }
  if(r.english)body.append(make("p","antique-source",r.english));
  body.append(make("code","internal",r.id),make("p","antique-source",r.source));
  const share=make("a","","打开该条目的独立链接");
  share.href="?category=antique&entry="+encodeURIComponent(r.id)+"#"+r.id;
  body.append(share);
  entry.append(summary,body);
  return entry;
}
function antiqueGroups(filtered){
  const groups=[
    ["英雄池古董",filtered.filter(r=>r.heroes.length)],
    ["其他古董定义",filtered.filter(r=>!r.heroes.length&&!r.obsolete)],
    ["停用古董",filtered.filter(r=>r.obsolete)]
  ];
  return groups.filter(([,records])=>records.length).map(([title,records])=>{
    const group=make("section","relic-group antique-group");
    group.append(make("h3","",title+" · "+records.length+" 件"));
    const grid=make("div","results antique-grid");
    grid.append(...records.map(antiqueCard));
    group.append(grid);
    return group;
  });
}
function appendRelicDetails(container,record){
  if(record.relatedSkill){
    container.append(make("p","relic-skill",record.relatedSkill.text));
    container.append(make("p","relic-source",record.relatedSkill.source));
  }
  if(record.translated)container.append(make("p","relic-source","效果根据客户端英文说明翻译，数值来自同版配置。"));
  if(!record.exclusive){
    const owners=make("details","relic-extra");
    owners.append(make("summary","","查看适用英雄"));
    const links=make("div","relic-owner-links");
    for(const hero of [...record.heroes].sort((a,b)=>collator.compare(a.name,b.name))){
      const link=make("a","",hero.name);
      link.href="?category=relic&hero="+encodeURIComponent(hero.key)+"#catalog";
      links.append(link);
    }
    owners.append(links);
    container.append(owners);
  }
  if(!record.stats.length)return;
  const stats=make("details","relic-extra");
  stats.append(make("summary","","查看基础配置数值"));
  const values=make("dl","relic-values");
  for(const field of record.stats){
    const label=make("dt","",field.label);
    label.title=field.key;
    values.append(label,make("dd","",field.values.join(" / ")+(field.unit??"")));
  }
  stats.append(values);
  container.append(stats);
}
function heroDirectory(){
  const grid=make("div","relic-hero-index");
  for(const [key,hero] of relicHeroes){
    const exclusive=hero.items.filter(({record})=>record.exclusive).length;
    const button=make("button","relic-hero");
    button.type="button";
    button.dataset.hero=key;
    const label=make("span","relic-hero-label");
    label.append(make("strong","",hero.name),make("span","",exclusive+" 件专属 · 共 "+hero.items.length+" 件"));
    button.append(picture(artwork.heroes[key],"hero-avatar",64,36),label);
    button.addEventListener("click",()=>{heroSelect.value=key;resetResults();$("results-count").scrollIntoView({block:"start"});});
    grid.append(button);
  }
  return grid;
}
function relicGroups(filtered){
  const known=new Set(filtered.map(r=>r.id));
  const byGroup=[["英雄专属",[]],["主池共享",[]],["补充池共享",[]]];
  for(const {record,pool} of byHero.get(heroSelect.value).items){
    if(known.has(record.id))byGroup[record.exclusive?0:pool==="main"?1:2][1].push(record);
  }
  return byGroup.filter(([,rows])=>rows.length).map(([label,rows])=>{
    const group=make("section","relic-group");
    group.append(make("h3","",label+" · "+rows.length+" 件"));
    const grid=make("div","results relic-result-grid");
    grid.append(...rows.map(card));
    group.append(grid);
    return group;
  });
}
function render({deepLink=false}={}){
  populateHeroes();
  tierSelect.disabled=["relic","antique"].includes(category);
  if(tierSelect.disabled)tierSelect.value="";
  $("relic-help").hidden=category!=="relic";
  $("antique-help").hidden=category!=="antique";
  $("results-tip").textContent=category==="relic"?"展开条目可看完整效果和配置数值":category==="antique"?"展开条目查看属性与所有合成路线":"点开条目查看数值和来源";
  for(const button of $("categories").children)button.setAttribute("aria-pressed",String(button.dataset.type===category));
  const filtered=filterRecords();
  const linkId=deepLink?params.get("entry"):"";
  if(category==="antique"&&filtered.length){
    const linkedItem=linkId?filtered.find(r=>r.id===linkId):undefined;
    const displayed=linkedItem?[linkedItem]:filtered;
    $("results-count").textContent=(heroSelect.value?byHero.get(heroSelect.value).name+" · ":"")+"共 "+displayed.length+" 件古董";
    $("results").replaceChildren(...antiqueGroups(displayed));$("paging").hidden=true;
    if(linkId&&$(linkId)){$(linkId).open=true;requestAnimationFrame(()=>$(linkId)?.scrollIntoView({behavior:"instant"}));}
    return;
  }
  if(category==="relic"&&!heroSelect.value&&!q.value.trim()&&!linkId){
    $("results-count").textContent=relicHeroes.length+" 名英雄 · "+relics.length+" 件纪念品";
    $("results").replaceChildren(heroDirectory());$("paging").hidden=true;return;
  }
  if(category==="relic"&&heroSelect.value&&filtered.length){
    const heroKey=heroSelect.value;
    $("results-count").replaceChildren(
      picture(artwork.heroes[heroKey],"selected-hero-avatar",50,28),
      make("span","",byHero.get(heroKey).name+" · "+filtered.length+" 件纪念品")
    );
    $("results").replaceChildren(...relicGroups(filtered));$("paging").hidden=true;
    if(linkId&&$(linkId)){$(linkId).open=true;requestAnimationFrame(()=>$(linkId)?.scrollIntoView({behavior:"instant"}));}
    return;
  }
  if(linkId&&idMap.has(linkId)){
    const index=filtered.findIndex(r=>r.id===linkId);
    if(index>=0)page=Math.floor(index/pageSize);
  }
  const pageCount=Math.max(1,Math.ceil(filtered.length/pageSize));
  page=Math.min(page,pageCount-1);
  const start=page*pageSize;
  const current=filtered.slice(start,start+pageSize);
  $("results-count").textContent=filtered.length?"共 "+filtered.length+" 条 · 当前 "+(start+1)+"–"+(start+current.length):"共 0 条";
  $("results").replaceChildren(...current.map(card));
  if(!current.length)$("results").append(make("p","empty","没有匹配的强化。可尝试用技能名或清除部分筛选。"));
  $("paging").hidden=pageCount<2;
  $("page").textContent=(page+1)+" / "+pageCount;
  $("prev").disabled=page===0;
  $("next").disabled=page>=pageCount-1;
  if(linkId&&$(linkId)){
    $(linkId).open=true;
    requestAnimationFrame(()=>$(linkId)?.scrollIntoView({behavior:"instant"}));
  }
}
function resetResults(){page=0;render();updateUrl();}
$("filters").addEventListener("submit",event=>event.preventDefault());
$("filters").addEventListener("reset",event=>{
  event.preventDefault();q.value="";heroSelect.value="";tierSelect.value="";category="";resetResults();
});
q.addEventListener("input",resetResults);
heroSelect.addEventListener("change",()=>{if(heroSelect.value&&!["relic","antique"].includes(category))category="hero";resetResults();});
tierSelect.addEventListener("change",resetResults);
for(const [id,delta] of [["next",1],["prev",-1]])$(id).addEventListener("click",()=>{
  page+=delta;render();$("results-count").scrollIntoView({block:"start"});
});
for(const link of document.querySelectorAll("[data-query],[data-category]"))link.addEventListener("click",()=>{
  q.value=link.dataset.query??"";category=link.dataset.category??"";heroSelect.value="";tierSelect.value="";resetResults();
});
render({deepLink:true});
