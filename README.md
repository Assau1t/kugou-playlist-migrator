# Kugou Playlist Migrator

将**酷狗音乐**中的「我喜欢」及全部自建歌单，自动化、安全地迁移到**网易云音乐**与 **QQ 音乐**的本机 CLI 工具。

## 核心特性

- **100% 本地运行**：不经过任何第三方歌单迁移网站，不保存明文密码；酷狗与网易云本地接口仅绑定 `127.0.0.1`。
- **酷狗全量无过滤抓取**：通过本机 `KuGouMusicApi` 扫码拉取账号全部歌单，避免公开分享链接丢失下架/未公开曲目，同时生成本地 JSON 备份。
- **高准确率多维打分引擎**：
  - OpenCC 繁体→简体归一与全半角标准化，兼容粤语/港台/日文歌单；
  - 自动过滤伴奏、翻唱、DJ、Remix 污染；
  - 默认开启「无录音室原版时同歌手 Live 兜底」（可通过 `--no-live-fallback` 关闭）；
  - VIP / 绿钻歌曲正常迁入，真正无版权灰歌自动拦截至人工审核清单。
- **两阶段安全写入 + 人工补录闭环**：
  - 先跑只读 `dry-run` 生成 Markdown 报告与可编辑的 `*_review_list.csv`；
  - `apply` 写入严格**只增不删、自动去重、分批限速、遇到频控自动退避重试**；
  - 对少量跨语种译名差异曲目，只需在 CSV 的 `selected` 列填 `1`/`2`/`3` 或目标平台 Song ID，运行 `apply-review` 即可一键批量补录。

---

## 一、环境要求

在一台全新电脑上运行前，请先安装：

1. **Python 3.10+**（安装时勾选 Add to PATH）
2. **Node.js 18+**（自带 `npm`，用于运行本地酷狗与网易云 API 服务）
3. **Git**

---

## 二、新电脑一键部署

```powershell
# 1. 克隆仓库
git clone https://github.com/Assau1t/kugou-playlist-migrator.git
cd kugou-playlist-migrator

# 2. （推荐）创建并激活 Python 虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. 安装 Python 依赖
pip install -r requirements.txt

# 4. 一键拉取并安装本地 Node.js API 依赖（KuGouMusicApi + NeteaseCloudMusicApiEnhanced）
python -m src.cli setup
```

> **网络代理提示**：如果克隆 GitHub 或 `npm install` 较慢/超时，可传入本机代理地址：
> ```powershell
> python -m src.cli setup --proxy http://127.0.0.1:7897
> ```

验证环境与单元测试：
```powershell
pytest -v
```

---

## 三、完整迁移步骤

所有运行产物（酷狗导出备份、匹配缓存、报告、临时会话）均存放在本地 `output/` 目录（已被 `.gitignore` 忽略）。

### 第 1 步：导出酷狗歌单（只需执行一次）

```powershell
python -u -m src.cli fetch-kugou
```

- 命令会生成并在屏幕上弹出酷狗登录二维码（同时保存至 `output/kugou_qr.png`），用手机**酷狗音乐 App** 扫码确认即可。
- 默认导出「我喜欢」+ 所有**自建歌单**至 `output/kugou_export.json`；若需连同收藏的他人歌单一起导出，可加 `--include-collected`。

---

### 第 2 步：迁移到网易云音乐

#### 2.1 只读预演（不修改账号）
```powershell
python -u -m src.cli dry-run --target netease
```
完成后查看：
- `output/netease_migration_report.md`（各歌单匹配率总览与待确认详情）
- `output/netease_review_list.csv`（Excel 直接打开，含候选直链与 Song ID）

#### 2.2 正式写入网易云（支持 3 种登录方式）
- **方式 A：手机网易云 App 扫码（默认）**
  ```powershell
  python -u -m src.cli apply --target netease
  ```
- **方式 B：电脑浏览器 Cookie 登录（推荐，免扫码）**
  1. 浏览器登录 `https://music.163.com`，按 `F12` → **Application（应用）** → **Cookies** → `https://music.163.com`；
  2. 复制 `MUSIC_U` 的值，执行：
     ```powershell
     python -u -m src.cli apply --target netease --cookie "MUSIC_U=<你的MUSIC_U值>"
     ```
- **方式 C：手机号 + 短信验证码**
  ```powershell
  python -m src.cli send-sms --phone <手机号>
  python -u -m src.cli apply --target netease --phone <手机号> --captcha <验证码>
  ```

---

### 第 3 步：迁移到 QQ 音乐

QQ 音乐批量搜索与写入均需要携带登录态（匿名搜索约 10 次后会触发风控）。

#### 3.1 获取 QQ 音乐浏览器 Cookie
1. 电脑浏览器打开并登录 `https://y.qq.com`；
2. 按 `F12` → **Application（应用）** → **Cookies** → `https://y.qq.com`；
3. 找到以下两个字段的值（或直接从 Network 请求头复制整段 Cookie）：
   - `uin`（或 `wxuin`，带前导 `o` 也可以，脚本会自动清洗）
   - `qm_keyst`（或 `qqmusic_key`）

#### 3.2 只读预演（复用同一份 `kugou_export.json`）
```powershell
python -u -m src.cli dry-run --target qq --cookie "uin=<你的uin>; qm_keyst=<你的qm_keyst>"
```
完成后查看 `output/qq_migration_report.md` 与 `output/qq_review_list.csv`。登录态会自动缓存至 `output/.qq_session.json`，下一步无需重复粘贴。

#### 3.3 正式写入 QQ 音乐
```powershell
python -u -m src.cli apply --target qq
```

---

### 第 4 步：人工确认差异曲目并一键补录（可选）

对于极少数跨语种译名差异（例如日文片假名原题、作曲者与演唱者署名差异）或无录音室原版的歌曲：

1. 用 Excel 打开 `output/qq_review_list.csv`（或 `output/netease_review_list.csv`）；
2. 对照候选曲目与直链，在最左侧 **`selected`** 列填入：
   - `1` / `2` / `3`：采用对应第 1 / 2 / 3 个候选；
   - 或直接填入目标平台的**正整数 Song ID**；
   - 留空或填 `skip`：跳过不录入。
3. 保存 CSV 后执行补录：
   ```powershell
   # 补录 QQ 音乐
   python -u -m src.cli apply-review --target qq

   # 补录网易云音乐
   python -u -m src.cli apply-review --target netease
   ```

---

### 第 5 步：清理本地临时会话（强烈建议）

迁移全部完成后，运行以下命令删除本地临时登录态文件与二维码图片（不会删除你的 `kugou_export.json` 备份与迁移报告）：

```powershell
python -m src.cli cleanup
```

如需更彻底的安全保障，可在网易云/QQ 音乐网页版点击一次退出登录，使之前复制的浏览器 Cookie 立即失效。

---

## 四、常用参数与排查

| 场景 | 命令/说明 |
|---|---|
| 只测试或迁移单个歌单 | 加上 `--only "歌单名称"`，如 `dry-run --target qq --only "日系"` |
| 不允许用 Live 版替代原版 | 加上 `--no-live-fallback` |
| 触发平台频控（如 405） | 脚本内置自动退避重试；若仍中断，直接重新运行同一条 `apply` 命令即可断点续跑，已写入的歌曲会自动去重跳过 |
| 强制重新扫码登录 | 加上 `--relogin` |

## 项目结构

```text
kugou-playlist-migrator/
├── requirements.txt           # Python 依赖
├── vendor/netease-api/        # 本地网易云 API 启动包装（node_modules 由 setup 安装）
├── src/
│   ├── cli.py                 # 统一 CLI 入口
│   ├── setup_env.py           # 一键初始化本地 Node API 依赖
│   ├── models.py              # 数据模型与酷狗歌名解析
│   ├── kugou_server.py        # 本地 Node 子进程管理（仅 127.0.0.1）
│   ├── kugou_client.py        # 酷狗扫码与无过滤分页导出
│   ├── matcher.py             # 简繁归一、版本防错配、多维打分与缓存
│   ├── qq_matcher.py          # QQ 音乐搜索适配器
│   ├── reporter.py            # Markdown 与可编辑 CSV 报告生成
│   ├── review_importer.py     # 解析用户编辑后的 review_list.csv
│   ├── netease_writer.py      # 网易云登录与去重分批写入
│   └── qq_writer.py           # QQ 音乐 Cookie 登录与去重分批写入
└── tests/                     # 单元测试套件（离线全 Mock，零外部依赖）
```
