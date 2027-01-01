# ColorForge SSE

## 游戏内插件 · In-game plugin

[ColorForge Live](./live/) 为 Skyrim SE 1.5.97 和 SKSE64 2.0.20 提供 C++20 游戏内编辑器。[安装与构建说明](./live/README.md) · [预览图](./live/preview.png)

[ColorForge Live](./live/) is the native C++20 editor for Skyrim SE 1.5.97 and SKSE64 2.0.20. [Build and test guide](./live/README.md#build)

## 桌面版 · Desktop 0.2

| 语言 / Edition | 源码 / Source | 构建说明 / Build instructions |
| --- | --- | --- |
| 简体中文 | [zh-CN](./zh-CN/) | [Windows x64 构建说明](./zh-CN/构建说明.txt) |
| English | [en](./en/) | [Build on Windows x64](./en/Build%20Instructions.txt) |

每个语言目录都可以独立构建桌面程序和命令行工具。使用 64 位 Python 3.12，在所选目录按构建说明安装依赖，再运行下方的 BodySlide 导出测试。测试在临时目录中检查主包内的分组、工程和源数据，并验证缺件或篡改时能否拦截导出。测试无需游戏文件或 BodySlide。

Each edition builds both the desktop app and the CLI. Use 64-bit Python 3.12 and follow the build instructions in your chosen directory. After installing the dependencies, run the BodySlide export test below. It checks groups, projects and source files in the main ZIP and verifies that missing or altered files are rejected. This test uses temporary fixtures and runs without Skyrim or BodySlide.

```powershell
.\.venv\Scripts\python.exe tests\bs_export.py
.\.venv\Scripts\python.exe tests\physics_export.py
```

第二项测试检查 SMP 引用、主包中的物理 XML、缺失依赖提示和文件完整性。实际重刷体型时，请在项目设置中指定自己的 `BodySlide x64.exe`，或设置环境变量 `BODYSLIDE_EXE`。保留原 Mod 和所需的身体滑块。

The second test covers SMP references, bundled XML files, missing dependency warnings and file integrity. For real mesh builds, select your own `BodySlide x64.exe` in Project settings or set `BODYSLIDE_EXE`. Keep the original mod and any required body sliders.
