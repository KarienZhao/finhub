# 版本管理与回退指南

目标：每一次同步到 GitHub 的代码都能对应一个明确的提交和版本标签，
任何一个历史状态都可以精确查看或回退。

---

## 1. 基本约定

1. **一次同步 = 一个提交**。不把多个不相关的改动混在同一个提交里。
2. **提交信息说明「问题 + 改动 + 影响文件」**， `feat:` / `fix:` / `docs:` / `chore:` / `refactor:` 开头。
3. **每个可交付状态打一个附注标签**（annotated tag），标签一旦推送不再移动。
4. 标签命名：`vMAJOR.MINOR.PATCH`
   - `MAJOR`：架构或不兼容变更
   - `MINOR`：新增模块 / 接口
   - `PATCH`：缺陷修复、文档、样式调整
5. 标签与 [CHANGELOG.md](../CHANGELOG.md) 条目一一对应。

当前版本：`v0.2.2`（提交 `1f49911`）。

---

## 2. 查看历史与追溯

```bash
# 查看提交时间线（带标签）
git log --oneline --decorate --graph --all

# 列出所有版本标签及其指向的提交
git tag -n

# 查看某个版本的完整改动
git show v0.2.1 --stat

# 查看某个文件的演进历史
git log --oneline --follow -- frontend/js/app.js

# 查看某个版本下某个文件的内容（不切换分支）
git show v0.2.0:backend/app/services/verdict.py

# 对比两个版本
git diff v0.2.0..v0.2.2 --stat
```

---

## 3. 回退方式

### 3.1 只想看旧版本，不改变当前代码

```bash
# 方式 A：把旧版本检出到独立目录，不影响当前工作区
git worktree add ../finhub-v020 v0.2.0
cd ../finhub-v020

# 方式 B：只提取某个旧文件
git show v0.2.0:frontend/js/app.js > /tmp/app-old.js
```

用完删除工作树：`git worktree remove ../finhub-v020`

### 3.2 回退单个文件（推荐用于小范围修复）

```bash
# 把某个文件恢复到 v0.2.1 的状态
git checkout v0.2.1 -- frontend/js/app.js
git commit -m "fix: 将 app.js 回退到 v0.2.1 版本"
git push origin HEAD
```

### 3.3 撤销某个提交的改动（推荐用于整版本回退）

`git revert` 会生成一个新的「反向提交」，**不改写历史**，适合已经推送到远端的版本。

```bash
# 撤销单个版本
git revert 1f49911

# 撤销一段连续提交（按时间从新到旧逐个撤销）
git revert 1f49911 fb99ba6

# 推送撤销结果
git push origin HEAD
```

如果撤销时遇到冲突：解决冲突后 `git add -A && git revert --continue`；
放弃则 `git revert --abort`。

### 3.4 硬回退到某个版本（谨慎）

**会改写远端历史**，协作场景下其他人拉取时会出现分叉；仅在确认无人基于该版本工作时使用。

```bash
git reset --hard v0.2.1
git push --force-with-lease origin HEAD
```

> `--force-with-lease` 比 `--force` 安全：如果远端在你操作期间有新提交，会拒绝覆盖。

### 3.5 从任意旧版本重新开始（不删除历史）

```bash
git checkout -b fix/rollback-from-v020 v0.2.0
# 在新分支上修复后再合并回 main
```

---

## 4. 数据回退说明

代码版本可以回退，但**本机 SQLite 数据不会随 Git 回退**：

- 位置：`backend/data/finhub.db`（已在 `.gitignore` 中，不上传）。
- 里面保存分析快照、自选库与缓存；回退代码不会清空这些数据。
- 若需要恢复旧代码对应的分析状态，删除库文件后重新启动服务即可全量重采：

```bash
rm backend/data/finhub.db     # Windows PowerShell: Remove-Item backend\data\finhub.db
# 重启后端服务后会重建空库
```

> 删除前请确认不再需要当前自选备注等本地数据。

---

## 5. 发布检查清单

每次同步到 GitHub 前：

- [ ] 工作区无未提交改动：`git status --short` 为空
- [ ] 提交信息说明问题、改动与影响文件
- [ ] 前端改动执行 `node --check frontend/js/app.js`
- [ ] 后端改动执行语法检查并回归核心接口
- [ ] 有界面改动时做浏览器截图或点击验证
- [ ] 打标签：`git tag -a vX.Y.Z -m "版本说明"`
- [ ] 推送代码与标签：`git push origin HEAD && git push --tags`
- [ ] 在 `CHANGELOG.md` 补充对应条目

> 本仓库的远端推送在受限网络环境下需要关闭沙箱代理执行 `git push`；
> 提交身份使用 `-c user.name=KarienZhao -c user.email=karien@users.noreply.github.com`。
