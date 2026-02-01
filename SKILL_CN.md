---
name: aio-resp-skill
description: "采集 Google AI Mode (AIO) 的回答与来源，用于从 prompts.json 批量抓取 AI Overview 的回答、引用与来源，并输出到按 ID 分文件的 JSON。"
---

# AIO 回答采集 Skill（中文翻译版）

> 说明：这是 `SKILL.md` 的中文翻译版本，仅供阅读与参考，不作为触发入口。

## 工作流程（主线）

1. **定位 prompts.json**（或向用户确认路径）。
2. **生成搜索 URL**（每条 prompt 使用 udm=50、aep=11）。
3. **拷贝本地 Chrome Profile** 到输出目录内的 `.chrome_profile`，隔离运行环境。
4. **运行爬虫** 获取 AI Mode 回答与右侧相关链接。
5. **自动重试失败样本**（缺少回答/引用/来源）。
6. **汇报仍失败的 ID**，给出 `--ids` 的重跑命令。

## 快速开始（默认）

在包含 `prompts.json` 的项目目录执行：

```powershell
python aio-resp-skill/scripts/aio_resp_runner.py --prompts prompts.json --out aio_resp_outputs
```

输出：

- `aio_resp_outputs/responses/response_id_<id>.json`（每条 prompt 一个文件）
- `aio_resp_outputs/search_urls.txt`（生成的 URL 清单）

无 bundle 文件、无 raw HTML。

## 必需输入

- `prompts.json`：与示例一致的结构（id、prompt 及其余元数据字段）。

## 输出结构

参考 `references/response_template.jsonc`。脚本行为：

- 使用 `prompt.prompt` 作为 `prompt.content`
- 其余字段原样写入 `prompt.*`
- 写入 `response.final_answer`（尾部追加引用标号）
- 填充 `response.citations` 与 `sources.web_pages`

## 失败判定与重试

以下任一条件成立即视为失败：

- `response.final_answer` 为空
- `response.citations` 为空
- `sources.web_pages` 为空
- 存在 `error` 字段

默认自动重试 2 次。仍失败时输出 ID，便于单独重跑：

```powershell
python aio-resp-skill/scripts/aio_resp_runner.py --prompts prompts.json --out aio_resp_outputs --ids 3,7
```

## 运行提示

- **验证码**：若出现验证码，在打开的 Chrome 窗口手动完成验证。
- **历史记录**：使用复制的 Profile，不污染真实浏览历史。
- **最佳实践**：尽量关闭 Chrome 再开始拷贝，以减少锁文件。

## 资源清单

- `scripts/aio_resp_runner.py` — 核心运行脚本
- `references/response_template.jsonc` — 输出格式模板
