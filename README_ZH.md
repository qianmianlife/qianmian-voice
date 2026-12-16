# 千面声匣 · QianmianVoice

[![CI](https://github.com/qianmianlife/qianmian-voice/actions/workflows/ci.yml/badge.svg)](https://github.com/qianmianlife/qianmian-voice/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](https://github.com/qianmianlife/qianmian-voice)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)

**[English](README.md)** | **简体中文**

> **Windows 专属 · 本地优先、零后门的 AI 语音输入与选中文本语音改写工具**（Typeless / Wispr Flow 免费开源平替）。
> 基于阿里官方 **SenseVoice-Small (ONNX int8)** 离线免费语音识别、经全量源码审计的 **CapsWriter-Offline（MIT）** 中文后处理内核，叠加原创**无焦点黑曜石悬浮波形胶囊**、**原剪贴板无损保护上屏**、**Typeless 风格 AI 口语整理**与**选中文字语音改写/翻译**。

![千面声匣 QianmianVoice 实机界面预览](assets/preview.png)

---

## 核心特性

- **100% 本地免费离线语音识别（约 0.15 秒出字）**：基于 `sherpa-onnx` + `SenseVoice-Small (int8 ONNX)`，支持中/英/粤/日/韩混合识别；内置静音裁剪、轻声增益归一与长语音低能量谷自动分段。
- **Typeless 风格 AI 口语整理（可选）**：自动去掉“呃、嗯、那个”等口癖、重复结巴与说话中途改口，整理为自然精炼的书面表达；原生支持 DeepSeek、硅基流动、阿里百炼、Google Gemini、OpenAI、自定义 OpenAI 兼容接口，以及 **0 费用全离线本机 Ollama**。
- **选中文字语音改写 / 翻译（`Ctrl + Alt` 曜紫金模式）**：在任意软件中先鼠标选中文字，按 `Ctrl + Alt` 说出指令（例如“翻译成地道英文”“改得更委婉专业”“提炼成 3 条要点”），再按 `Alt` 即可原地替换；未选中文字时按 `Ctrl + Alt` 可直接按语音指令生成正文上屏。
- **原剪贴板无损保护**：自动备份并还原你原本剪贴板中的文字和截图，打完字不会冲掉刚截的图。
- **无焦点悬浮波形胶囊**：录音时显示流畅实时声波，绝不抢占当前输入框焦点。
- **强中文与中英混排后处理**：支持拼音/音素模糊热词、易错别名（`|`）、上下文防误杀黑名单（`~~~`）、正则规则、成语保护中文 ITN（口语数字转阿拉伯数字且不误伤“一心一意”等成语）、中英自动加空格及繁转简。
- **可自检的零后门安全架构**：由自动化测试 `tests/test_security_audit.py` 在每次提交强制校验（禁用 `subprocess`/`pickle`/`winreg`/遥测 SDK、锁死外连白名单、非键盘记录器式 `WH_KEYBOARD_LL` 热键、API Key 使用 Windows DPAPI 账号级物理隔离加密）。

---

## 快速安装与启动（Windows 10 / 11）

### 1. 克隆仓库并安装依赖

```powershell
git clone https://github.com/qianmianlife/qianmian-voice.git
cd qianmian-voice

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 2. 一键下载离线 SenseVoice 模型（约 230 MB，仅首次需要）

```powershell
python scripts/download_model.py
```

该脚本直接从官方 `k2-fsa/sherpa-onnx` GitHub Releases 下载并安全解压（拦截软/硬链接穿越）官方模型包到 `models/` 目录，并对 `model.int8.onnx` 与 `tokens.txt` 做严格的 **SHA-256 完整性校验**（如网络较慢，可通过 `--url <镜像地址>` 指定镜像，校验同样生效）。

### 3. 启动使用

- **无黑窗静默启动**：双击 `启动声匣.vbs` 或 `launch.vbs`（软件常驻右下角系统托盘）
- **生成桌面快捷方式**：在终端执行 `powershell -ExecutionPolicy Bypass -File .\创建桌面快捷方式.ps1`
- **调试日志启动**：运行 `启动声匣（调试日志）.bat` 或命令行执行 `qianmian-voice`

---

## 默认快捷键

| 操作 | 默认热键 | 悬浮胶囊状态 |
| :--- | :--- | :--- |
| 开始 / 结束语音输入 | 单按 **左 Alt** 或 **右 Alt** | 翡翠绿胶囊 |
| 选中文字语音改写 / 翻译（未选字则直接语音生成） | **`Ctrl + Alt`** → 说指令 → **`Alt`** | 曜紫金胶囊 |
| 放弃本次录音 | **`Esc`** 或点胶囊右侧 `✕` | 立即取消 |
| 打开设置、热词库、历史记录与安全声明 | 双击托盘图标 | 深色设置面板 |

所有快捷键、触发方式（点按开关 / 按住说话）、本地或云端 ASR、AI 整理风格和热词词库均可在设置页可视化修改。

---

## 安全与隐私保障（零后门）

1. **语音识别纯本地内存处理**：纯 `.onnx` + `tokens.txt` 权重，无 `.pkl/.pt` 代码执行风险；默认本机离线模式不上传任何音频。
2. **0 遥测 / 0 账号 / 0 静默更新**：自动化 AST 安全测试（`tests/test_security_audit.py`）扫描 `src/voice_typist/` 全部源码，禁止引入高危模块或未授权外连域名；关闭 AI 整理或改用本机 Ollama 即为 0 外连纯离线软件。
3. **非键盘记录器设计**：Win32 `WH_KEYBOARD_LL` 仅检查你设定的触发键与 `Esc`，绝不记录、缓存或输出任何其他按键。
4. **密钥物理隔离加密**：可选填写的 LLM / 云端 ASR API Key 通过 Windows DPAPI（当前用户作用域）加密存放在系统账号独立保险箱（`%LOCALAPPDATA%\VoiceTypistUserSecrets\secrets.json`），软件目录和 `data/config.json` 中零密钥残留。

安全架构详情与漏洞反馈流程见 [SECURITY.md](SECURITY.md)。

---

## 本地测试

```powershell
pytest -v
```

测试套件涵盖 AST 零后门安全审计、PySide6 离屏 UI 冒烟测试、Windows DPAPI 密钥隔离、Win32 热键状态机、中文热词/ITN/口语清理流水线、AI 润色离线 Mock 测试，以及本地模型存在时的 SenseVoice 真实中英文识别基准测试。

---

## 开源致谢与许可声明

本项目在以下优秀开源项目的基础上二次创新构建，内置源码 MIT 原文及外部依赖/模型权重许可分级清单见 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)：

- **[HaujetZhao/CapsWriter-Offline](https://github.com/HaujetZhao/CapsWriter-Offline)**（MIT）：内置于 `src/voice_typist/chinese_core/` 的中文拼音音素模糊热词、正则替换、成语保护中文 ITN 与中英混排格式化模块；
- **[opencc-python-reimplemented (OpenCC)](https://github.com/yichen0831/opencc-python)**（Apache-2.0，pip 依赖）：纯 Python 繁简转换引擎；
- **[k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)**（Apache-2.0）& **[FunAudioLLM/SenseVoice](https://github.com/FunAudioLLM/SenseVoice)**（源码 MIT；用户另行下载的 `SenseVoice-Small` 预训练权重遵循 [FunASR `MODEL_LICENSE`](https://github.com/modelscope/FunASR#license)）：本地离线 ONNX 语音识别引擎与预训练模型。

---

## 开源协议与维护方

本项目采用 [MIT 许可证](LICENSE) 开源。

由 **[千面人生 · 千面工坊 (QianmianLife)](https://qianmianlife.com)** 开源维护。
