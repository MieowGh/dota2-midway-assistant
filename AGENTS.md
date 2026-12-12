# dota2-midway-assistant 项目协作约定

本项目的 GitHub 公开仓库为 [MieowGh/dota2-midway-assistant](https://github.com/MieowGh/dota2-midway-assistant)（默认分支 `main`）。以下约定适用于整个项目。

## 仓库与配置边界

1. 伴随仓库 `D:\AI\codex\dota2-midway-augments` 仅作为只读数据源参考，禁止修改其中任何文件（尤其是未提交的 `planner*.js`）。
2. 本地 `settings.json` 保存本机 32 位 Dota 2 GSI 令牌与个人关注配置，始终排除在 Git 提交之外，且任何脚本或测试均不得覆盖或改写该文件。
3. 仓库已公开，严禁提交任何密钥、访问令牌、恢复码或本机凭据。

## 每次修改后同步

1. 完成代码修改后，运行全量测试 `.\.venv\Scripts\python.exe -m pytest`，确认全部通过且本地 `settings.json` 未被改动。
2. 检查本次变更并排除敏感信息、构建产物与本地配置，将修改提交到 Git 并推送到 `origin/main`（除非用户明确要求暂缓）。
3. 推送后核对本地 `HEAD` 与 `origin/main` 最新提交一致后再报告同步成功；遇到分支冲突时保留双方历史，禁止强制推送。

## 更新同步打包与发布 Release

凡涉及功能更新或问题修复的对外更新，须同步完成重新打包并发布对应的 GitHub Release：

1. **重新打包 EXE**：确认 `Dota2MidwayAssistant.exe` 未在运行后，执行 `.\.venv\Scripts\python.exe scripts/build_exe.py` 生成单文件 `dist/Dota2MidwayAssistant.exe`（在 Paseo 协作中打包任务默认派单给 Codex）。
2. **同步根目录 EXE**：打包验收通过后，将最新 `dist/Dota2MidwayAssistant.exe` 同步覆盖到项目根目录的 `Dota2MidwayAssistant.exe`（与 `settings.json` 同目录），便于直接双击使用。
3. **版本标签约定**：基于最新已有标签递增版本号（如 `1.0` 后修复版用 `1.0.1`，功能更新用 `1.1.0`）；禁止覆盖或强制推送已有标签。
4. **同步发布 GitHub Release**：
   - 将源码提交推送至 `origin/main` 后，创建并推送对应版本标签：`git tag <version>`、`git push origin <version>`。
   - 使用 GitHub CLI 发布同名 Release，附上简要中文更新说明并上传最新单文件产物：
     ```powershell
     gh release create <version> dist/Dota2MidwayAssistant.exe --title "<version>" --notes "<更新说明>"
     ```
   - 推送完成后核对远端标签与 Release 资产均已就绪再汇报完成；若当前环境未安装 `gh` 或尚未登录授权，必须明确说明受阻原因并给出产物路径，不得静默跳过 Release 发布。
