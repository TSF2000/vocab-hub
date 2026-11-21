# 界面优化方案：文件下载页按钮统一 + 管理后台信息架构拆分

- 日期：2026-11-21
- 代码基线：`master`（`a51e0d8 feat(files): batch move selected files into a folder`）
- 范围：仅方案设计。确认后再改代码
- 实施状态：**未开始，工作区未做任何改动**

---

## 1. 结论摘要

1. 两个问题有同一个根因：**按钮与表单样式是按页面各写一份的**。全站 10 个视图里存在 5 套 `.btn` 定义，尺寸、配色、主按钮类名（`.solid` / `.primary`）都不一致；管理后台则只有一个 `/admin` 入口，账号管理与词库管理被塞在同一个 3000+ 行文件里。
2. 文件下载页的「新建目录」是目前唯一一个**居中标题下的孤立按钮**：`Files.vue` 的 `.brand` 居中页头 + `.brand-ops` 按钮（`Files.vue:9-12`、`494-523`），而站内管理型页面（`Teacher.vue:4-14`、`Schedule.vue:4-13`、`Settings.vue:3-12`）统一采用「左侧标题 + 右侧操作」的 `.head` 结构。
3. 建议新增一个全局控件层 `frontend/src/styles/controls.css`，只放按钮、行内小按钮、输入框、表单标签、表单错误、弹窗操作区这些**无业务语义的基础控件**；在 `main.js` 引入，不引入任何新依赖。
4. 文件下载页改为标准管理页头部：左侧 kicker/标题/统计，右侧 `.btn.ghost`「＋ 新建目录」（仅管理员）。文件行操作降级为 `.mini`，与词库管理的单词行操作一致；弹窗里的原生 `input.inp` 改为 `el-form + el-input`。
5. 管理后台拆为三个独立页面，共用一个 `AdminTabs` 子导航：
   - `/admin`（词库管理，`Admin.vue`）
   - `/admin/accounts`（账号管理，新增 `AdminAccounts.vue`）
   - `/admin/settings`（系统设置，复用现有 `Settings.vue`）
6. `/admin` 继续保留为词库管理页，不做重定向，旧书签不失效；`/admin/settings` 不变；账号管理此前没有独立 URL，因此不存在需要兼容的旧地址。顶部导航项建议从「词库管理」改名为「管理后台」，激活判断改为 `startsWith('/admin')`。
7. 三个页面全部挂 `requiresAdmin`，管理员可见；教师、学生、游客完全看不到新入口，直接输入 URL 会被现有路由守卫送回 `/`。**本轮不涉及后端接口、数据库、权限模型。**
8. 本轮只迁移与本次目标直接相关的 4 个页面（`Files.vue`、`Admin.vue`、`Settings.vue`、新增 `AdminAccounts.vue`）到全局控件；其余页面保留现状，列在后续批量清理清单里，避免一次改动同时承担"信息架构拆分 + 9 个页面视觉回归"两类风险。

---

## 2. 现状核实

### 2.1 文件下载页的「新建目录」入口

当前结构（`frontend/src/views/Files.vue`）：

```text
            LIBRARY · MATERIALS
                 文件下载
        共 9 个文件 · 3 个目录
             [＋ 新建目录]      ← 居中，孤立一行，仅管理员
```

| 位置 | 事实 |
|---|---|
| `Files.vue:3-12` | 居中 `.brand` 页头，`.brand-ops` 里放一个 `.btn`「＋ 新建目录」 |
| `Files.vue:494-523` | `.brand` 居中排版；`.brand-ops` 只负责 `margin-top: 12px` |
| `Files.vue:720-765` | 自定义 `.btn`：12.5px、`padding: 8px 18px`、透明底、`--accent-2` 文字；主按钮叫 `.btn.solid`，危险按钮叫 `.btn.danger` / `.btn.dangerous` |
| `Admin.vue:55-84` | 词库管理把动作放在左对齐的 `.toolbar` 里：导入/补例句/补词根用 `.btn ghost`，新增用 `.btn primary` |
| `Teacher.vue:4-14` | `.head`：左侧标题，右侧 `.head-actions`，次操作 `.btn ghost`、主操作 `.btn primary` |
| `Settings.vue:3-12` | `.head`：左侧标题，右侧「返回词库管理」`.btn ghost` |
| `Admin.vue:236` | 导入 PDF 弹窗里还有第二个「＋ 新建目录」入口，用的是 `.lnk` 下划线文字链 |

观感差的直接原因不是"按钮颜色"，而是**页面头部结构和管理页不一致**：孤立的居中按钮既不是主操作（主操作应是每行的"下载"），也没有和标题形成"标题左、操作右"的稳定关系；同时它使用的 `.btn` 与全站 `.btn` 的尺寸、主按钮命名都不同。

### 2.2 按钮/表单样式的实际分布

同一个 `.btn` 在 10 个视图里各写一份，主要差异如下：

| 文件 | 基础 `.btn` | 变体 | 与其他页面的差异 |
|---|---|---|---|
| `Admin.vue:2152-2183` | 透明底、`--accent-2`、13px、`10px 22px` | `.primary` | 使用了 `.btn.ghost`（第 80-82 行），但**文件内没有定义 `.ghost`**，三个按钮实际落到基础样式 |
| `Settings.vue:395-438` | 透明底、`--ink`、13px、`10px 22px` | `.primary` `.danger` | hover 变强调色；危险色 `#c0392b` |
| `Files.vue:720-765` | 透明底、`--accent-2`、12.5px、`8px 18px` | `.solid` `.danger` `.dangerous` | 主按钮叫 `.solid`，危险实心按钮叫 `.dangerous` |
| `Quiz.vue:1085-1116` | 透明底、`--accent-2`、13px、`11px 26px` | `.primary`（`11px 30px`） | 尺寸明显更大 |
| `Teacher.vue:530-549` | 无边框、12.5px、`9px 18px` | `.primary` `.ghost` | ghost 是卡片底 + 边框 |
| `Schedule.vue:750-769` | 无边框、12.5px、`9px 18px` | `.primary` `.ghost` | 同上 |
| `Audit.vue:438-456` | 无边框、12.5px、`9px 18px` | `.ghost` | 同上 |
| `Dictionary.vue:1018-1039` | 卡片底、`--ink`、12.5px、`8px 20px` | 无 | hover 变强调色 |
| `Marks.vue:497-514` | 透明底、`--accent-2`、13px | `.primary` `.danger` | 危险色 `#c94f4f` |
| `Assignments.vue` / `HistoryDetail.vue` | 各自一份 | `.primary` `.danger` | 尺寸与 hover 行为各异 |

由此带来的具体问题：

1. **同一语义两个名字**：主按钮在 `Files.vue` 叫 `.solid`，在其余页面叫 `.primary`；危险实心按钮在 `Files.vue` 叫 `.dangerous`。
2. **尺寸不统一**：垂直内边距出现 8 / 9 / 10 / 11px 四种；字号 12.5 / 13px 混用。
3. **状态不统一**：hover 有的改边框色、有的改文字色；禁用透明度有 `.55` 和 `.6` 两种。
4. **幽灵按钮未定义**：`Admin.vue` 的 `.btn.ghost` 没有对应样式，工具栏三个按钮与主按钮之外的层级关系没有表达出来。
5. **表单也有两套**：`Admin.vue` / `Files.vue` 用原生 `.inp`（各自定义一遍），`Settings.vue` 与新建账号弹窗用 `el-input`。

### 2.3 `Admin.vue` 的实际结构（为什么会"乱"）

| 行号 | 内容 |
|---|---|
| 1-10 | 居中页头「词库管理」+「系统设置 →」文字链 |
| 12-53 | **账号管理面板**：账号列表、显示已删除、新建账号 |
| 55-84 | 词库工具栏：搜索、来源筛选、导入 PDF、补例句、补词根、新增单词 |
| 86-120 | 例句 / 词根两组筛选 chips |
| 122-196 | 批量选择、单词行、分页 |
| 200-749 | 4 个词库弹窗：PDF 导入、编辑单词、补例句、补词根 |
| 751-771 | **新建账号弹窗** |
| 805-872 | **账号脚本**：`loadAccounts` / `openAccountCreate` / `submitAccount` / `removeAccount`，并混在同一个 `onMounted` 里 |
| 874-1821 | 词库脚本：搜索、筛选、增删改、批量选择、补例句、补词根、PDF 解析与导入 |
| 1823-3245 | 样式：词库样式 + 账号样式（账号相关在 `3139-3244`） |

账号功能约占 **63 行模板 + 68 行脚本 + 106 行样式**，本身是完整的一块，只是和词库共用了一个文件与一个 `onMounted`。这是拆分的天然切口，不需要重写业务逻辑。

### 2.4 路由与导航现状

| 位置 | 事实 |
|---|---|
| `router/index.js:18-19` | `/admin` → `Admin.vue`；`/admin/settings` → `Settings.vue`；两者都是 `requiresAuth + requiresAdmin` |
| `App.vue:16` | 顶部导航只有管理员可见的「词库管理」→ `/admin`，激活判断是 `$route.path === '/admin'` |
| `App.vue:30` | 用户菜单里已有「管理后台」→ `/admin` |
| `Settings.vue:11` | 页头右上角「返回词库管理」→ `/admin` |
| `components/StaffTabs.vue:1-42` | 教师端已有的页内子导航模式：学生 / 排课 / 审计，三个路由共用一个 pill 选项卡 |
| `router/index.js:36-44` | 现有守卫：`requiresAdmin` 非管理员回 `/`；`requiresAuth` 未登录跳 `/login?redirect=...` |

`StaffTabs` 证明"一个角色 + 多个子页面 + 页内 pill 选项卡"是项目已经接受的导航模式，管理后台直接复用这个模式即可，不需要新的导航组件体系。

### 2.5 权限与可见性现状

- 管理后台三个功能都只对 `role === 'admin'` 开放；教师端 `教学管理` 只对 `admin / teacher` 开放；学生与游客没有管理入口。
- 账号管理目前只能通过 `/admin` 页面看到；教师端 `Teacher.vue` 另有一套"新建学生 / CSV 批量建号"，与本轮账号管理拆分**不冲突、也不合并**。

---

## 3. 方案一：按钮与表单统一

### 3.1 设计原则

1. **一套基础控件，页面只写业务样式**。按钮、行内小按钮、输入框、表单标签、表单错误、弹窗操作区进入全局样式；页面 scoped 样式只保留布局与业务展示。
2. **沿用现有视觉语言**：继续使用 `--soft / --edge / --accent / --accent-2 / --card / --ink / --zh / --muted` 这套 CSS 变量，三套主题（暖纸 / 纯白 / 夜间）自动生效，不新增颜色常量（危险色沿用现有 `#c94f4f`）。
3. **沿用现有交互**：胶囊按钮、细边框、hover 变边框色、主按钮实心强调色，与 `Admin.vue` / `Settings.vue` / `Quiz.vue` 当前观感一致，不做视觉换皮。
4. **不引入 UI 框架、不引入 CSS 预处理器**，只新增一个普通 CSS 文件。

### 3.2 统一定义

新增 `frontend/src/styles/controls.css`，在 `main.js` 中于 Element Plus 样式之后引入：

```js
import 'element-plus/dist/index.css'
import './styles/controls.css'
```

建议的控件规格：

| 类名 | 规格 | 用途 |
|---|---|---|
| `.btn` | 13px / 700；`padding: 9px 20px`；胶囊；透明底；`1px solid var(--soft)`；文字 `--accent-2`；hover 边框 `--edge` 且文字 `--accent`；`focus-visible` 2px 强调色描边；禁用 `opacity: .55`；`white-space: nowrap` | 页面级按钮默认态 |
| `.btn.primary` | 背景/边框 `--accent`，白字；hover `opacity: .92` | 页面主操作（保存、开始、移动到、新建） |
| `.btn.ghost` | 背景 `--card`，边框 `--soft`，文字 `--zh`；hover 边框 `--accent` 且文字 `--accent` | 次级操作（取消、导入、补例句、新建目录） |
| `.btn.danger` | 文字与边框红色（`#c94f4f`）；hover 淡红底 | 需要强调但不实心的删除 |
| `.btn.danger-solid` | 红底白字 | 确认删除弹窗的最终动作 |
| `.mini` | 11.5px / 600；`padding: 4px 12px`；胶囊；卡片底 + 细边框；文字 `--zh` | 行内操作（编辑、删除、预览、下载、移动） |
| `.mini.primary` | 淡强调底 + 强调文字 | 行内主操作（下载、启用） |
| `.mini.danger` | 红色文字 + 红色细边框 | 行内删除 |
| `.inp` | 100% 宽；`1px solid var(--soft)`；卡片底；`--ink`；圆角 10px；`padding: 9px 12px`；13px；focus 边框 `--accent` | 原生输入框/文本域（词库大表单继续使用） |
| `.field-label` | 12px / 700；`--muted` | 原生表单的字段标签 |
| `.form-error` | 12px；`#c94f4f` | 字段级错误 |
| `.form-actions` | `display:flex; justify-content:flex-end; gap:10px` | 弹窗底部操作区 |

取值说明：

- 基础尺寸采用 `Admin.vue` / `Settings.vue` / `Quiz.vue` 已经使用的 13px + `10px 22px` 视觉量级，略收紧到 `9px 20px`，避免在文件行里显得过大。
- 主按钮统一命名为 `.primary`，文件页现有 `.solid` 一并改名；危险实心按钮统一为 `.danger-solid`，文件页现有 `.dangerous` 改名。
- `.btn.ghost` 采用 `Teacher.vue` / `Schedule.vue` / `Audit.vue` 已有的"卡片底 + 细边框"样式，让"次级操作"在三个主题下都有明确层次。
- `.mini` 采用 `Admin.vue` 单词行的行内按钮规格，文件行操作直接对齐词库行操作。

> 注意：页面 `<style scoped>` 的优先级高于全局样式。迁移到全局控件的页面必须**删除本地的 `.btn*` / `.mini` / `.inp` 定义**，否则全局规则会被覆盖，等于没统一。

### 3.3 本轮迁移范围

| 页面 | 处理 | 理由 |
|---|---|---|
| `Files.vue` | 删除本地 `.btn*`，改用全局；调整页头与操作层级 | 本次问题 1 的直接对象 |
| `Admin.vue` | 删除本地 `.btn*`，改用全局 | 与文件页同属管理后台，拆分时一起收口 |
| `Settings.vue` | 删除本地 `.btn*`，改用全局 | 管理后台第三个页面 |
| `AdminAccounts.vue`（新增） | 直接使用全局控件，不复制按钮样式 | 新页面不再制造第五套样式 |

**本轮不动**：`Quiz.vue`、`Marks.vue`、`Teacher.vue`、`Schedule.vue`、`Audit.vue`、`Dictionary.vue`、`Assignments.vue`、`HistoryDetail.vue`。

这些页面的本地 `.btn` 会继续覆盖全局样式，视觉保持现状，不会因本轮改动产生回归。后续可做一轮纯样式清理：逐个删除本地 `.btn/.mini` 定义并做三主题截图核对，每次一个提交；这一步不影响功能，独立于信息架构拆分。

### 3.4 文件下载页的具体改法

**页头：从居中改为"标题左、动作右"**

```text
现在                                  改后
        LIBRARY · MATERIALS           LIBRARY · MATERIALS
             文件下载                 文件下载                 [＋ 新建目录]
    共 9 个文件 · 3 个目录             共 9 个文件 · 3 个目录
         [＋ 新建目录]
```

- 模板改为与 `Teacher.vue` / `Settings.vue` 相同的 `.head` 结构：左侧 `<div>` 放 kicker / `h1` / `.muted`，右侧 `.head-actions` 放按钮。
- 「＋ 新建目录」使用 `.btn.ghost`，仅 `isAdmin` 渲染；非管理员页头右侧为空，不出现空白占位。
- 删除 `.brand` / `.brand-ops` 的居中样式，改为 `.head` / `.head-actions`（左右布局、`gap: 20px`、`margin-bottom: 18px`），样式写在本页 scoped 中，沿用现有页面的写法。

**操作层级：页面级 vs 行级**

| 位置 | 改前 | 改后 |
|---|---|---|
| 页头「新建目录」 | `.btn`（透明、12.5px、孤立居中） | `.btn.ghost`（右侧，次级操作） |
| 批量条「移动到」 | `.btn primary solid` | `.btn.primary` |
| 批量条「取消选择」 | `.btn` | `.btn.ghost` |
| 文件行「预览」 | `.btn` | `.mini` |
| 文件行「下载」 | `.btn.solid` | `.mini.primary` |
| 文件行「移动」 | `.btn` | `.mini` |
| 文件行「删除」 | `.btn.danger` | `.mini.danger` |
| 弹窗「取消」 | `.btn` | `.btn.ghost` |
| 弹窗「保存 / 确认」 | `.btn.primary.solid` | `.btn.primary` |
| 删除弹窗「确认删除」 | `.btn.dangerous` | `.btn.danger-solid` |

这样文件行与词库管理的单词行（`Admin.vue:177-180` 的「编辑 / 删除」使用 `.mini`）保持同一视觉密度，页面级动作与行级动作的层级也更清楚。

**弹窗表单：统一到 Element Plus**

- 新建/重命名目录、移动/重命名文件两个弹窗，改为 `el-form label-position="top"`：
  - 目录名：`el-input`（`maxlength="40"`，`clearable`）。
  - 目标目录：继续用 `el-select`，加 `.filter-select.wide` 或 `width: 100%`。
  - 文件名：`el-input`。
- 错误提示保留 `.form-error`（进入全局样式），不再用原生 `<input class="inp">`。
- 保留现有校验逻辑与接口调用，不改交互流程。

**导入弹窗里的第二个「新建目录」**

`Admin.vue:236` 当前是 `.lnk`（下划线文字链）。建议改为 `.mini` 按钮（`＋ 新建目录`），与"目标目录"下拉同一行；它属于三级动作，不应抢过主按钮的视觉权重。若希望保持轻量，也可保留文字链，但需在方案确认时明确（见 §9 D5）。

### 3.5 表单规范（与按钮一起固定下来）

| 场景 | 规范 |
|---|---|
| 列表筛选下拉 | 继续使用 `App.vue:533-587` 已有的 `.filter-select` 胶囊样式，不另写 |
| 弹窗表单 | `el-form label-position="top"` + `el-input` / `el-select`，与账号弹窗、系统设置页一致 |
| 大块原生表单（词库编辑） | 继续用原生 `input/textarea + .inp`，但 `.inp` 来自全局，不再页面内重复定义 |
| 字段错误 | 统一 `.form-error`，红字紧贴字段下方 |
| 弹窗底部 | 统一 `.form-actions`：取消在左、主操作在右；危险确认单独用 `.btn.danger-solid` |

---

## 4. 方案二：管理后台信息架构拆分

### 4.1 目标结构

```text
管理后台（仅管理员）
├── 词库管理    /admin             Admin.vue         单词 CRUD、PDF 导入、补例句、补词根
├── 账号管理    /admin/accounts    AdminAccounts.vue 账号列表、新建、删除、显示已删除
└── 系统设置    /admin/settings    Settings.vue      本地模型服务地址与模型名
```

三个页面顶部共用 `AdminTabs`（与教师端 `StaffTabs` 同一形态）：

```text
[ 词库 ] [ 账号 ] [ 系统设置 ]
ADMIN · VOCABULARY
词库管理
共 1,234 个单词 · 增删改后立即生效
```

### 4.2 路由表

`frontend/src/router/index.js`：

```js
{ path: '/admin', name: 'admin', component: () => import('../views/Admin.vue'),
  meta: { requiresAuth: true, requiresAdmin: true } },
{ path: '/admin/accounts', name: 'admin-accounts', component: () => import('../views/AdminAccounts.vue'),
  meta: { requiresAuth: true, requiresAdmin: true } },
{ path: '/admin/settings', name: 'admin-settings', component: () => import('../views/Settings.vue'),
  meta: { requiresAuth: true, requiresAdmin: true } }
```

- 三个路由都挂 `requiresAdmin`，复用现有守卫，不新增权限逻辑。
- 组件继续使用动态 `import()`，与现有路由写法一致。

### 4.3 旧入口如何处理

| 旧入口 | 处理 | 结果 |
|---|---|---|
| 顶部导航「词库管理」→ `/admin` | **保留 URL**，改名为「管理后台」，激活判断改为 `startsWith('/admin')` | 书签/历史记录仍可用 |
| 用户菜单「管理后台」→ `/admin` | 保持不变 | 进入词库管理，再通过子导航切换 |
| `Settings.vue` 的「返回词库管理」链接 | 移除，改为顶部 `AdminTabs` | 三个页面间平级切换，不再有"返回"层级感 |
| `Admin.vue` 标题下的「系统设置 →」文字链 | 移除，改为 `AdminTabs` 的「系统设置」页签 | 入口更显性 |
| 旧 `/admin/settings` | **完全不变** | 原有书签继续有效 |
| 账号管理 | 此前没有独立 URL，不需要重定向 | 新地址 `/admin/accounts` |
| 可选：`/admin/users` | 不建议新增别名 | 避免制造第二套命名；若确认需要，可加一条 `redirect` |

**不做**：`/admin` 自动跳到某个子页；用 query 参数控制 tab（如 `/admin?tab=accounts`）。前者会让旧书签失去"词库管理"语义，后者会让三个页面共享一个组件，反而回到"塞在一起"的老路。

### 4.4 `AdminTabs.vue`（新增）

- 直接复用 `components/StaffTabs.vue` 的结构与样式：`inline-flex` 胶囊容器 + 三个 `router-link`，激活态 `--accent-soft` 底 + `--accent` 字。
- 三个页签：`/admin` 词库、`/admin/accounts` 账号、`/admin/settings` 系统设置。
- 激活判断用 `$route.path` 精确匹配，避免 `/admin` 与 `/admin/accounts` 同时高亮。
- 放置位置：每个页面 `<div class="page">` 内、页头之前，与 `Teacher.vue` / `Schedule.vue` / `Audit.vue` 的 `StaffTabs` 位置一致。
- 预计 50 行左右（模板 + 样式），不引入状态管理。

### 4.5 `AdminAccounts.vue`（新增）迁移清单

从 `Admin.vue` 原样搬出，不改业务逻辑：

| 来源 | 内容 |
|---|---|
| `Admin.vue:12-53` | 账号管理面板：标题、显示已删除开关、新建按钮、账号列表、角色标签、删除按钮 |
| `Admin.vue:751-771` | 新建账号弹窗（`el-form` + `el-input` + `el-select`） |
| `Admin.vue:797-799` | `getAdminUsers` / `createAdminUser` / `deleteAdminUser` 三个 API 导入 |
| `Admin.vue:805-810` | `accounts` / `accountsLoading` / `includeDeleted` / `accountDialog` / `accountSaving` / `accountForm` |
| `Admin.vue:812-866` | `loadAccounts` / `openAccountCreate` / `submitAccount` / `removeAccount` |
| `Admin.vue:802` | `authState`（用于隐藏当前登录管理员的删除按钮） |
| `Admin.vue:3139-3244` | `.account-*`、`.role`、`.deleted-role`、`.deleted-toggle` 样式 |

新页面结构：

```text
AdminTabs
ADMIN · ACCOUNTS
账号管理
管理员可创建学生、教师与管理员账号，初始密码统一为 123456   [显示已删除] [+ 新建账号]

账号列表（保持现有行式布局）
```

- 新增 `onMounted(loadAccounts)`；`Admin.vue` 的 `onMounted` 只保留 `loadPageSources()` 与 `load()`。
- 删除按钮继续使用 `.mini.danger`（来自全局控件）。
- **不新增**搜索、分页、角色筛选、批量操作等本期未要求的功能。

### 4.6 `Admin.vue` 拆分后保留什么

保留全部词库能力，行为不变：

- 页头改为 `AdminTabs + ADMIN · VOCABULARY + 词库管理 + 单词总数`。
- 删除账号面板、账号弹窗、账号脚本、账号样式。
- 删除「系统设置 →」文字链与 `.settings-link` 样式。
- 删除本地 `.btn` 定义，改用全局控件。
- `onMounted` 去掉 `loadAccounts()`。

预计净减少约 **220 行**（模板 −63、脚本 −68、样式 −106，新增 `AdminTabs` 约 +6）。

### 4.7 `Settings.vue` 调整

- 顶部加入 `AdminTabs`。
- 移除「返回词库管理」链接（`Settings.vue:11`），因为三个页面已经平级。
- 删除本地 `.btn` 定义，改用全局控件（`.btn.ghost` / `.btn.primary` / `.btn.danger`）。
- 业务逻辑、字段、接口全部不动。

### 4.8 `App.vue` 导航调整

| 位置 | 改前 | 改后 |
|---|---|---|
| `App.vue:16` 文案 | 词库管理 | 管理后台 |
| `App.vue:16` 激活判断 | `$route.path === '/admin'` | `$route.path.startsWith('/admin')` |
| `App.vue:30` 用户菜单 | 管理后台 → `/admin` | 不变 |

理由：拆分后 `/admin` 只是三个子页面之一，顶部继续叫「词库管理」会让用户在账号页/设置页看到"词库管理"高亮，语义不清。改为「管理后台」后，顶部表达"角色入口"，页内 `AdminTabs` 表达"具体功能"。

### 4.9 权限与可见性矩阵

| 角色 | 顶部导航 | 用户菜单 | `/admin` | `/admin/accounts` | `/admin/settings` |
|---|---|---|---|---|---|
| 管理员 | 「管理后台」可见 | 「管理后台」 | 可见：词库页签高亮 | 可见：账号页签高亮 | 可见：系统设置页签高亮 |
| 教师 | 无管理后台；仍有「教学管理」 | 无 | 守卫跳 `/` | 守卫跳 `/` | 守卫跳 `/` |
| 学生 | 无 | 无 | 守卫跳 `/` | 守卫跳 `/` | 守卫跳 `/` |
| 游客 | 无 | 无 | 跳 `/login?redirect=/admin` | 同理 | 同理 |

- 管理员同时是 staff，仍保留「教学管理」入口，与现状一致。
- 三个页面的所有接口本来就要求管理员（账号接口、设置接口、词库写接口），本轮不新增/不修改接口。
- 后端的 `require_admin` 与前端路由守卫形成双保险；直接调用接口仍是 403。

---

## 5. 改动文件与工作量

| 文件 | 改动 | 预计量 |
|---|---|---|
| `frontend/src/styles/controls.css` | **新增**：`.btn` 及变体、`.mini`、`.inp`、`.field-label`、`.form-error`、`.form-actions` | 新增约 110-130 行 |
| `frontend/src/main.js` | 引入全局控件样式 | +1 行 |
| `frontend/src/components/AdminTabs.vue` | **新增**：管理后台三页签 | 新增约 50 行 |
| `frontend/src/views/AdminAccounts.vue` | **新增**：从 `Admin.vue` 迁出账号管理 | 新增约 230-260 行 |
| `frontend/src/views/Admin.vue` | 删除账号区块与本地按钮样式；接入 `AdminTabs`；页头去设置链接 | 净减约 220 行（模板 −63 / 脚本 −68 / 样式 −106 / 新增 +6，另有按钮样式替换） |
| `frontend/src/views/Settings.vue` | 接入 `AdminTabs`；移除返回链接与本地按钮样式 | 约 −45 / +8 行 |
| `frontend/src/views/Files.vue` | 页头改左右布局；按钮换全局类；行操作改 `.mini`；弹窗表单改 `el-form` | 约 +45 / −55 行 |
| `frontend/src/router/index.js` | 新增 `/admin/accounts` 路由 | +2 行 |
| `frontend/src/App.vue` | 导航文案与激活判断 | +2 / −2 行 |
| `docs/plans/2026-11-21-ui-consistency-and-admin-ia-design.md` | 本文档 | 新增 |

**总计：2 个新组件 + 1 个全局样式 + 6 个既有文件调整；无后端、无 API、无数据库、无新依赖。**

改动量评级：**M**（中等）。风险集中在 CSS 覆盖与路由激活，不在业务逻辑。

---

## 6. 验证方案

### 6.1 构建与静态检查

1. 改动前再次执行 `git status`，确认没有与本次无关的未提交改动；若有，先报告、不提交、不还原。
2. `cd frontend` → `npm run build`，确认无编译错误。
3. 若需要通过 `8000` 查看，按 README §6 将 `frontend/dist` 同步到 `backend/dist`；**重启 8000 或推送远端前先征得确认**。开发模式用 `npm run dev`（5173）验证即可，不需要重启后端。

### 6.2 手工用例

| # | 场景 | 期望 |
|---|---|---|
| 1 | 管理员登录 | 顶部显示「管理后台」；点击进入 `/admin` |
| 2 | 三个页签 | 词库/账号/系统设置分别高亮；切换不刷新整页；浏览器前进后退正常 |
| 3 | 账号管理 | 列表加载；新建学生/教师/管理员；删除；勾选「显示已删除」；当前管理员自己的删除按钮不显示 |
| 4 | 词库管理 | 总数、搜索、来源筛选、单词 CRUD、批量删除、分页均正常；PDF 导入、补例句、补词根弹窗正常 |
| 5 | 系统设置 | 读取、保存、测试连接、深度测试、恢复默认均正常 |
| 6 | 文件下载（管理员） | 页头右侧「＋ 新建目录」；新建/改名/删除目录；移动文件；批量移动；预览/下载/删除文件；行操作视觉与单词行一致 |
| 7 | 文件下载（非管理员） | 无「新建目录」、无复选框、无移动/删除、无批量条；分组列表正常 |
| 8 | 权限 | 教师/学生/游客直接访问 `/admin`、`/admin/accounts`、`/admin/settings`，分别被重定向到 `/` 或 `/login` |
| 9 | 三主题 | 暖纸/纯白/夜间下按钮、禁用态、hover、focus-visible、表单错误提示对比度正常 |
| 10 | 移动端 | 720px 以下页头换行、页签可横向滚动、文件行操作不溢出、弹窗宽度正常 |

### 6.3 视觉核对

- 并排截图：`Files.vue` 页头 vs `Teacher.vue` 页头；`Files.vue` 行操作 vs `Admin.vue` 单词行操作；`Settings.vue` 按钮 vs 文件页按钮。
- 重点看：胶囊圆角、边框色、主/次操作层级、行内按钮密度、夜间模式对比度。

---

## 7. 实施顺序与提交计划

建议分两个主题提交，便于单独回滚：

1. **`style(ui): unify buttons and form controls`**
   - `frontend/src/styles/controls.css`
   - `frontend/src/main.js`
   - `frontend/src/views/Files.vue`
   - `frontend/src/views/Settings.vue`（按钮部分）
   - `frontend/src/views/Admin.vue`（按钮样式部分）
2. **`refactor(admin): split vocabulary, accounts and settings pages`**
   - `frontend/src/components/AdminTabs.vue`
   - `frontend/src/views/AdminAccounts.vue`
   - `frontend/src/views/Admin.vue`（账号区块迁出 + 页头调整）
   - `frontend/src/views/Settings.vue`（页签接入）
   - `frontend/src/router/index.js`
   - `frontend/src/App.vue`

提交前检查：

- `git status` 只包含本次主题相关文件。
- 不把 `frontend/dist`、`backend/dist`、临时截图等构建产物纳入提交（项目已忽略 dist）。
- 推送远端、重启 8000 服务前，先说明并等待确认。

---

## 8. 风险与回滚

| 风险 | 影响 | 应对 |
|---|---|---|
| 删除页面本地 `.btn` 后被其他 scoped 规则覆盖 | 局部按钮尺寸/颜色变化 | 迁移后逐页对照三个主题；控件值取现有页面中位值 |
| `/admin` 激活判断遗漏 | 账号/设置页顶部导航不高亮 | 改为 `startsWith('/admin')`，并手工验证三个 URL |
| 账号脚本迁移遗漏 | 账号列表不加载或重复加载 | 对照 §4.5 清单逐个搬移；`Admin.vue` 的 `onMounted` 去掉 `loadAccounts()` |
| `Admin.vue` 行号在实施时已变化 | 按行号删除会误删 | 实施时按函数名/模板区块定位，不按固定行号 |
| 文件页已有其他未提交改动 | 混合提交 | 实施前 `git status`；有无关改动先报告，不提交、不还原 |
| 全局样式影响未迁移页面 | 未迁移页面已有本地 `.btn`，会覆盖全局，预期无变化 | 抽查 `Quiz/Marks/Teacher` 等页面确认视觉未变 |

回滚：

- 样式层回滚：删除 `controls.css` 与 `main.js` 引入，恢复各页面本地 `.btn` 即可；业务代码不受影响。
- 信息架构回滚：恢复 `router/index.js` 与 `Admin.vue` 的账号区块即可；没有数据迁移，回滚无数据风险。

---

## 9. 待确认决策

| # | 决策 | 选项 | 推荐 | 影响 |
|---|---|---|---|---|
| D1 | 顶部导航文案 | 「管理后台」/ 保持「词库管理」 | **管理后台** | 保持"词库管理"会让账号/设置页的顶部高亮语义不清 |
| D2 | 文件页页头布局 | 左标题 + 右操作 / 保持居中、按钮单独一行 | **左标题 + 右操作** | 与 Teacher/Schedule/Settings 一致；改动约 15 行模板 + 10 行样式 |
| D3 | 按钮统一范围 | 仅本轮 4 个页面 / 本轮全站 10 个页面 | **仅本轮 4 个页面** | 全站清理需要 9 个页面视觉回归，建议单独一轮 |
| D4 | 账号页地址与命名 | `/admin/accounts`「账号管理」/ `/admin/users`「用户管理」 | **`/admin/accounts`** | 与现有"账号"用词一致（Admin.vue 内一直叫"账号管理"） |
| D5 | 导入弹窗的第二个「新建目录」 | 改为 `.mini` 按钮 / 保留 `.lnk` 文字链 | **改为 `.mini`** | 与文件页入口统一为"按钮"，避免同功能两种形态 |

确认 D1-D5 后按本文档实施；未收到反对意见时，按"推荐"列执行。

---

## 10. 明确不做的事

- 不引入新的 UI 框架、CSS 框架、图标库或状态管理。
- 不改后端接口、数据库表、权限模型、审计逻辑。
- 不合并教师端「教学管理」的学生管理与管理员「账号管理」。
- 不为账号管理新增搜索、分页、筛选、批量操作。
- 不把三个管理页面重新塞回一个带 query 参数的组件。
- 不在本轮做全站按钮清理（列入后续独立样式清理）。
