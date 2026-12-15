# Dota 2 迷乱奇境强化图鉴

双击 `index.html` 即可离线查看。英雄详情按古董池、装备池、合成模拟器、纪念品池、强化词条排列，顶部可切换到通用图鉴和原版全表。复制浏览器地址栏末尾的哈希（如 `#hero=hoodwink` 或 `#global=blessing`），可在同一份图鉴中直接打开该页。

合成模拟器仅显示当前英雄古董池、装备池及其配件。左侧默认选中关联成品最多的基础小件，可用中英文名搜索。右侧上排显示直接上级，「最终可合」列出间接成品，下排默认只显示一级配件与卷轴。点击任意物品可切换焦点，也可切换配方或点「展开底层」查看递归配件。古董和装备详情中的「在合成树查看 ↘」可直接定位。

## 目录结构

- `index.html`、`hero-style.css`、`hero-app.js` 是新版入口、样式和逻辑。
- `original.html`、`style.css`、`app.js`、`cosmic.webp` 保留原版页面。
- `catalog.json` 保留数据快照，`catalog.js` 以 `window.MIDWAY` 提供相同的数据，`art.js` 以 `window.MIDWAY_ART` 提供 `art/` 下的相对图片路径。
- `equipment-pool.js` 提供各英雄的装备池、装备标价和合成配方。装备及其配件使用 `art/items/` 和 `art/antique-items/` 中的本地图标。
- `crafting-graph.js` 提供合成模拟器的递归配方、物品标价和本地图标。

移动或分发时保留目录结构。两版均可直接在 `file://` 下读取本地脚本，无需启动服务器或构建。

## 更新客户端数据

1. 从同一版本的客户端配置重新整理数据。参考 `catalog.json` 的 `files` 字段更新强化、纪念品和古董定义，并用相同版本的英雄池、永久升级和塔罗配置更新相应记录。同步更新 `version`、`build`、`date` 和原文件哈希。
2. 同步替换 `catalog.json` 与 `catalog.js`，继续使用普通脚本赋值 `window.MIDWAY = {...};`。保持英雄键、条目 ID、英雄池的 `heroes[].pool` 以及镶嵌词条 `targetKeys` 指向的纪念品 ID 一致。页面会按新数据重算计数、配方和池子。
3. 如有新图，更新 `art/` 和 `art.js` 的 `heroes`、`relics`、`antiqueItems` 映射。同一映射中的路径均相对此目录。若英雄名单或属性发生变化，可在英雄技能记录中提供来自客户端 `AttributePrimary` 的 `heroAttribute`，值为 `strength`、`agility`、`intelligence` 或 `universal`。查不到属性的新增英雄仍可在「全部」中查看。

稀有度筛选使用四档配置中的非零值。固定值和邪异的每档增量可在「全部配置档」下查询。
