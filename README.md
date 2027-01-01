# ColorForge SSE

## 游戏内版 · ColorForge Live 0.1.1

[下载 SE 1.5.97 游戏内插件](./ColorForge-Live-0.1.1-SE-1.5.97.zip) · [界面预览](./source/live/preview.png) · [安装、配置与源码](./source/live/README.md)

用 MO2 安装并启用 ZIP，照常经 **SKSE64 2.0.20** 启动 **Skyrim SE 1.5.97**。需安装 **Address Library SE 1.5.x**。读档后切到第三人称，穿上服装并按 **F8**，即可给玩家装备的部件染色、切换材质、替换底色和法线、调整质感。点击「保存」后再进行游戏存档。无需运行 ColorForge.exe。

**面板打开时**，在面板外按住左键拖动可环绕角色、上下调整视角。滚轮向上拉近、向下拉远。单击中键恢复原视角，保留当前配色。关闭面板也会恢复视角。角色实际朝向保持不变。

**试用版**经过离屏渲染和模拟装备、相机测试，尚未完成 Skyrim 实机验证。建议先在独立存档试用。仅支持常规光照装备，跳过 True PBR。

[Download the in-game plugin](./ColorForge-Live-0.1.1-SE-1.5.97.zip) · [English quick start](./source/live/README.md#english)

Install the ZIP in MO2. Launch **Skyrim SE 1.5.97** through **SKSE64 2.0.20** with **Address Library SE**. In third person, press **F8** to edit dyes, materials, textures and surface detail on the player's outfit. Outside the panel, left-drag to orbit and tilt, scroll to zoom and middle-click to restore the view. Click Save, then save the game. This preview has been tested with offscreen D3D11 and simulated equipment and camera states. In-game verification is pending.

## 桌面版 · ColorForge SSE 0.2

**Skyrim SE / AE 服装补色助手 · Outfit recoloring and material editor**  
Windows x64 · 简体中文 / English · BodySlide · JSON / MCP

[中文使用说明](#zh) · [English guide](#en) · [AI / CLI](#ai)

| 文件 / File | 内容 / Contents |
| --- | --- |
| [ColorForge-SSE-0.2-zh-CN-win-x64.zip](./ColorForge-SSE-0.2-zh-CN-win-x64.zip) | 中文便携版 · Simplified Chinese |
| [ColorForge-SSE-0.2-en-win-x64.zip](./ColorForge-SSE-0.2-en-win-x64.zip) | 英文便携版 · English |
| [colorforge-sse-0.2.zip](./colorforge-sse-0.2.zip) | 可选 AI 调用技能 · Optional AI skill |
| [SHA256SUMS.txt](./SHA256SUMS.txt) | 全部压缩包的 SHA-256 校验值 · Checksums for all archives |

<a id="zh"></a>
## 桌面版中文使用说明

ColorForge 可以从配套的 GLB 或 glTF 中找出服装 Mod 缺少的配色。手里只有原 Mod 时，可以从全白示意或服装原色开始，分别调整布料、皮革、金属和装饰。多套颜色共用一组 BodySlide 工程，换体型时只需批量构建一次。

### 从一件服装开始

1. 选一个语言包并完整解压，保留 `_internal`，打开 `ColorForge\ColorForge.exe`。便携版已包含 Python 运行环境。
2. 拖入一份完整的 Skyrim SE / AE 服装 Mod。建议使用配置好的单个 MO2 Mod 目录或 ZIP，需包含装备和外观记录（ARMO / ARMA）、贴图及对应的 BodySlide 工程或成品 NIF。输出目录放在原 Mod、MO2 和游戏 Data 之外。
3. **已有多色模型**时，加入同款 GLB / glTF，可一次提供多个文件。工具按实际内容识别配色数量，默认跳过已有和疑似重复的方案。用“核对材质”检查对应关系。
4. **自己设计配色**时，点“分析并自定义”。在模型上选中部件，橙白描边会标出选区，其他部件变灰淡出。用色板调色，导入并缩放纹理，再在模型或 UV 视图放置图案。也可以复制已有配色继续修改。
5. 勾选本次要保留的配色，选择导出方式。需要预刷时在“项目设置”中指定 `BodySlide x64.exe`。生成后查看校验结果和安装说明，在 MO2 启动 BodySlide，按 `CF_…_Shared` 组批量构建。

### 材质与图案

16 个材质选项涵盖麻布、丝绸、皮革、金属等。可调粗糙度、金属度、高光亮度与反射强度，纹理缩放范围为 5% 至 800%。每个网格最多叠加 32 层图案，可用内置纹样或透明 PNG 制作印染、烫金、刺绣和发光效果。

想看同一块布料在不同尺寸下的效果，可在配色页读取 `ColorForge\AI接口\配方_织锦缩放示例.json`，对比 25% 和 75% 两个方案。独立的 PBR 面板支持拆分、合并 RMAOS 和 ORM 通道，以及生成 PNG 和 BC7 DDS。

### 选择导出方式

| 方式 | 如何使用 |
| --- | --- |
| 独立补丁 | 新建 ESP，记录数量允许时添加 ESL 标记。将补丁加载在原插件之后。 |
| 合并到原插件副本 | 在独立目录输出与原 ESP 或 ESL 同名的副本，保留原记录和 FormID。让合并包在 MO2 左侧覆盖原包，右侧保留原插件的位置。 |
| 仅共用 BodySlide | 取消所有配色勾选，确认仅导出共用 BS，不新增装备或插件。 |

**保留原 Mod 及依赖，同一套服装只启用一种导出方式。** 改变配色组合或切换模式可能改变新增装备的编号。先卸下旧装备并备份存档，原 Mod 更新后再重新生成。软件不会自动安装生成包。

可选的 SAM 染色资源需要 Screen Archer Menu 和 RaceMenu。游戏内使用 True PBR 需要 Community Shaders 及 True PBR。预览光照为近似效果，穿戴、物理和透明材质需在游戏内确认。详细步骤见 `ColorForge\使用说明.txt`。

<a id="en"></a>
## Desktop guide

ColorForge finds colors missing from a Skyrim SE or AE outfit mod by reading matching GLB or glTF files. With just the mod, start from a white design or the original colors and edit fabric, leather, metal and trim separately. All variants share one set of BodySlide projects, so one batch build updates every color.

### Start with one outfit

1. Extract either language package in full. Keep `_internal` next to `ColorForge\ColorForge.exe` and launch the executable. The portable app includes its Python runtime.
2. Drag in a complete outfit mod. A configured MO2 mod folder or ZIP should include armor and armor addon records (ARMO / ARMA), textures and matching BodySlide projects or built NIF meshes. Choose an output folder outside the source mod, MO2 and the game’s Data folder.
3. **To import colors**, add one or more matching GLB or glTF files. ColorForge detects the number of variants from the files and leaves existing colors and likely duplicates unchecked. Review uncertain matches in **Materials**.
4. **To design a color**, click **Customize** and select a part on the model. An orange and white outline marks the selection while other parts fade to gray. Pick a color, import and scale a texture, then place patterns on the model or UV view. You can also duplicate a variant and edit the copy.
5. Select all the colors you want to keep and choose an export mode. For a test build, set the path to `BodySlide x64.exe` in **Project settings**. Review the validation results and installation notes. Launch BodySlide through MO2, filter by the `CF_…_Shared` group and batch build once.

### Materials and patterns

Choose from 16 material options including linen, silk, leather and metal. Adjust roughness, metallic response, highlight brightness and reflection strength. Scale textures from 5% to 800%. Each mesh supports up to 32 pattern layers. Use built-in motifs or transparent PNGs for ink, foil, embroidery and glow.

Load `ColorForge\API\Recipe_Brocade_Scale.json` from the Colors page to compare the same fabric at 25% and 75% scale. The standalone PBR panel can split and pack RMAOS and ORM channels and generate PNG and BC7 DDS textures.

### Choose an export mode

| Mode | How to use it |
| --- | --- |
| Separate patch | Creates an ESP and applies the ESL flag when the new records fit. Load it after the original plugin. |
| Merge into a copy | Writes a separate copy with the original ESP or ESL filename, preserving existing records and FormIDs. Let the merged package win file conflicts in MO2’s left pane. Keep the original plugin position on the right. |
| Shared BodySlide only | Clear all color selections and confirm the shared BS export. This adds no items or plugins. |

**Keep the original mod and its dependencies. Use one export mode per outfit.** Changing the selection or mode can change new item IDs. Unequip previous items and back up your save first. Rebuild after a source mod update. ColorForge leaves installation to you.

Optional SAM dye resources require Screen Archer Menu and RaceMenu. In-game True PBR requires Community Shaders and True PBR. Preview lighting is approximate. Check fit, physics and transparency in game. See `ColorForge\User Guide.txt` for details.

<a id="ai"></a>
## AI / CLI

在程序的 `ColorForge` 目录打开 PowerShell 7。前两条命令可直接运行。第三条把示例路径换成自己的 Mod，只分析输入。原包缺少预刷模型时，先将环境变量 `BODYSLIDE_EXE` 指向可信的 `BodySlide x64.exe`。  
Open PowerShell 7 in the app’s `ColorForge` folder. The first two commands run as written. Replace the sample path in the third command to inspect your mod. If it lacks built meshes, first set `BODYSLIDE_EXE` to the full path of your trusted `BodySlide x64.exe`.

```powershell
.\ColorForgeCLI.exe --version
.\ColorForgeCLI.exe catalog
@{action='inspect';mod='D:\Mods\ExampleOutfit'} | ConvertTo-Json -Compress | .\ColorForgeCLI.exe ai
```

| 入口 / Interface | 用法 / Usage |
| --- | --- |
| JSON | `ColorForgeCLI.exe ai --request request.json` |
| MCP | `ColorForgeCLI.exe mcp` · stdio |
| Skill | `colorforge-sse/SKILL.md` · `scripts/Invoke-ColorForge.ps1` |

使用 Skill 时，将解压后的 `colorforge-sse` 文件夹与程序包顶层目录并排放置。安装到独立技能库时，可设置环境变量 `COLORFORGE_CLI` 指向可信的 `ColorForgeCLI.exe` 完整路径。接口示例在中文版的 `AI接口` 和英文版的 `API` 文件夹中。两种语言可互读相同输入的配色工程，请保留工程目录及原始输入。

For portable use, place the extracted `colorforge-sse` folder beside the top-level app folder. If your AI client keeps skills elsewhere, set `COLORFORGE_CLI` to the full path of the trusted `ColorForgeCLI.exe`. Find JSON requests and MCP examples in `API` or `AI接口`. Both editions can open each other’s projects when you keep the project folder and original inputs together.

## 组件与素材 / Components and assets

第三方组件许可见 `ColorForge/licenses`。相关素材归各自权利人所有。使用或分发前请核对原作者的许可。  
See `ColorForge/licenses` for third-party notices. Assets belong to their respective owners. Check the authors’ permissions before using or redistributing their work.
