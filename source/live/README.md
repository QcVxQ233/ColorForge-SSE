# ColorForge Live 0.1.1

[下载游戏内版](../../ColorForge-Live-0.1.1-SE-1.5.97.zip) · [镜头操作](#camera) · [完整界面图](preview.png) · [English quick start](#english) · [构建与测试](#build)

**Skyrim SE 1.5.97 专用试用版。** 游戏启动时由 SKSE 加载。读档后按 **F8**，在玩家穿着的服装上直接调色、换材质和试贴图。无需启动 ColorForge.exe，也无需生成 ESP、重刷 BodySlide 或覆盖原 Mod 的纹理。

自动测试使用离屏 D3D11 渲染，模拟玩家装备、镜头状态和存档回调。当前未在实际 Skyrim 进程中验证。首次使用建议在 MO2 的测试配置中启用，并另存一份游戏进度。

![染色、材质、纹理三个标签页的 D3D11 离屏截图，游戏中一次显示一个右侧面板](preview.png)

## 安装

1. 确认 Windows x64 上的 `SkyrimSE.exe` 为 **1.5.97.0**。安装 [SKSE64 2.0.20](https://skse.silverlock.org/) 以及 [Address Library for SKSE Plugins](https://www.nexusmods.com/skyrimspecialedition/mods/32444) 的 **Special Edition 1.5.x** 文件。需要支持功能级别 11.0 的 D3D11 显卡和系统的 D3DCompiler_47.dll。
2. 在 MO2 选择「从文件安装」，选中整个 ZIP，启用左侧的 Mod。保持原服装及其依赖启用。压缩包根目录就是 Data 内的内容，手动安装时将 `SKSE` 和 `textures` 两个目录合并到游戏的 `Data`。
3. 在 MO2 的 Data 视图检查下列路径，再从 MO2 照常启动 SKSE。不会有新的 ESP 需要在右侧勾选。

```text
Data/
  SKSE/Plugins/
    version-1-5-97-0.bin        来自 Address Library SE
    ColorForgeLive.dll
    ColorForgeLive.ini
    ColorForgeLive/
      UI.otf
      Heading.otf
      Guide.txt
      NOTICE.txt
  textures/ColorForge/Live/
    Brushed.png   Brushed_n.png
    Lattice.png   Lattice_n.png
    Quilt.png     Quilt_n.png
    Twill.png     Twill_n.png
```

## 第一次试色

1. 进入存档，切到**普通第三人称**，穿上一件普通布衣或护甲。关闭其他菜单，找光线稳定、安全的位置。**编辑期间世界继续运行。**
2. 按 **F8**，从顶部下拉框选择要编辑的部件。可在一次编辑中切换多个部件。右上角的 EN 或 中 切换语言。
3. 在「染色」用色板、取色器或六位十六进制值选色，调节强度与原图明暗。在「材质」选丝绸、黄金、皮革等 16 个选项之一，再微调粗糙度、金属度、高光亮度、反射强度、纹理细节和法线强度。手动染色会保留，想看到金属预设的自带颜色可先清除染色，再选预设。
4. 在「纹理」选择底色，例如 `Lattice.png`，点「匹配 _n」选中配套法线，也可分开选择。按住「对比」可暂看当前部件的原貌，松开恢复预览。「还原」只重置当前部件。
5. 点击 **保存** 应用这次编辑的所有部件，随后**在游戏内存档**。外观参数随同名 `.skse` 文件保存，请和 `.ess` 一起备份。打开面板时的自动存档只记录上次已应用的外观。按 **Esc**、**F8** 或 **×** 取消本次未应用的全部修改。失焦或打开其他菜单也可能取消编辑。

重新穿戴或下次读档时会重新应用。若要清除某件服装的效果，请穿上它，逐个部件点「还原」，再点击「保存」并在游戏里存档。卸载时退出游戏后从 MO2 禁用本插件即可。不要删除整份 `.skse` 文件，其他插件也可能使用它。

<a id="camera"></a>
## 从不同角度看衣服

先切到普通第三人称，再按 **F8**。收起下拉框，将鼠标移到**面板外的游戏画面**。镜头绕角色移动，角色朝向保持不变。

| 鼠标操作 | 效果 |
| --- | --- |
| 按住左键拖动 | 左右环绕，上下调整俯仰。松开左键即可继续编辑。 |
| 滚动滚轮 | 向上拉近看纹理，向下拉远看全身。 |
| 松开左键后单击中键 | 恢复打开面板时的角度和距离，保留服装草稿。 |

拖动面板内的滑块或滚动下拉列表时，镜头保持不动。关闭面板时视角自动复位。镜头操作沿用现有鼠标设置。缩放范围受游戏设置、场景碰撞和第三方镜头插件影响。

## 替换自己的纹理

将松散的 PNG 或 DDS 放入 `Data\textures\ColorForge\Live\`。也可以创建单独的 MO2 Mod，用相同相对路径存放。游戏内点「刷新列表」可以重读已在虚拟目录中可见的文件。新装的 MO2 Mod 需重启游戏才会挂载。建议将同一套底色和切线空间法线放在同一目录，例如 `Silk_d.dds` 和 `Silk_n.dds`。

| 模式 | 适用情形 |
| --- | --- |
| 保留褶皱 | 把花纹叠在衣服上，沿用局部明暗和法线起伏，按新底图的透明度混合。 |
| 直接替换 | 按纹理强度混合，100% 时使用新图的 RGB 或新法线方向。适合与原服装 UV 对齐的整张贴图。 |

两种模式都保留原服装的透明轮廓。染色和材质调整会继续作用在替换结果上。想查看未经调色的新图，可先点「还原」，再选择贴图。缩放支持 5% 至 800%，旋转支持 −180° 至 180°。法线方向跟随纹理旋转。

- 自定义贴图推荐 1K 或 2K，每边最多 4096 像素，单文件不超过 96 MiB。支持普通 PNG、常见 32 位 RGBA/BGRA、BC1/2/3/5/7 的二维 DDS。BC5 用于法线。列表最多 1024 项，支持根目录下四级子目录。
- 自动读取游戏当前使用的原贴图。新图需要松散文件，不能只放在 BSA 中。存档仅记录相对路径，跨电脑使用时请保留相同的文件和名称。
- 更新时按通道重算，单帧最多准备一个变更部件。生成结果最长边为 2048，保留 mip 链。未改动的通道继续使用原图。首次编译着色器、创建字体或上传大图可能会短暂停顿。

## 范围和兼容性

- 只处理玩家第三人称当前穿戴的 ARMO / ARMA 网格。按装备记录、槽位、节点、网格与原底图识别，同款的多件副本共用外观。每个存档最多记录 512 个部件。安装改动节点结构或贴图路径的服装更新后，可能需重新设定。
- 支持传统 BSLighting 的普通、环境映射和发光贴图材质。高光由原版光照参数和法线贴图的 Alpha 表达，粗糙度与金属度是近似效果。保留原有发光和环境贴图。过滤皮肤、身体参考、头发、True PBR 等特殊网格。不会编辑 NPC、第一人称手臂、武器或背包预览。
- 仅支持上述 SE 版本。AE 1.6.x、VR 和其他 SKSE 版本不会加载此构建。不要通过改版本号来跳过检查。
- 同时修改同一网格材质的其他插件可能影响结果。若其他插件接管了纹理或着色器，编辑器会尽量保留其改动。若同时更改相同高光参数，效果仍可能互相覆盖。

## 配置与排查

修改 `Data\SKSE\Plugins\ColorForgeLive.ini` 后重启游戏。用 MO2 时可以在优先级更高的独立 Mod 中覆盖配置。

| 设置 | 默认值 | 含义 |
| --- | --- | --- |
| ToggleKey | 66 | 十进制 DirectInput 扫描码。F7 为 65，F8 为 66，F10 为 68。 |
| Language | zh-CN | 设为 en 默认显示英文。面板切换仅在本次运行有效。 |
| UIScale | 100 | 面板比例，75 至 150。 |
| TextureLimit | 2048 | 生成贴图的最大边长。显存紧张时可以设为 1024 或 512。 |
| MouseSpeed | 100 | 同时调整面板光标和镜头拖动速度，50 至 200。 |
| InvertMouseY | 0 | 设为 1 同时反转光标纵向移动和镜头俯仰。 |

查看 `文档\My Games\Skyrim Special Edition\SKSE\ColorForgeLive.log` 和同目录下的 `skse64.log`。

| 现象 | 检查方法 |
| --- | --- |
| F8 无反应 | 确认由 SKSE 进入游戏、窗口在前台、已进入存档且关闭其他菜单。检查版本和地址库文件。若快捷键冲突，修改 ToggleKey。 |
| 日志出现 Conflicting input or render hook | 有其他插件占用了输入或渲染回调。请用精简的 MO2 配置排查。当前运行会禁用 ColorForge。 |
| 看不到任何部件 | 换一件使用常规光照的服装，切到第三人称，等待装备加载后点「刷新列表」。 |
| 无法转动镜头 | 关闭下拉框，在面板外按下左键再拖动。若仍无效，请保存或取消编辑，切到普通第三人称后重新按 F8，检查其他镜头插件。 |
| 贴图加载失败 | 确认路径和格式，检查是否缺少配套法线。选择「原贴图」或放回文件后刷新。 |
| 读档后没有效果 | 确认编辑后点击了保存并创建游戏存档，再检查同名 .skse、服装依赖和自定义贴图是否在当前配置中。 |

<a id="english"></a>
## English quick start

This preview targets Windows x64, Skyrim SE **1.5.97.0**, **SKSE64 2.0.20** and **Address Library SE** with `version-1-5-97-0.bin`. Install the ZIP in MO2, set `Language=en` in `SKSE/Plugins/ColorForgeLive.ini` and launch the game through SKSE. You can also switch languages in the panel. No ESP or separate ColorForge app is required.

Load a save, equip an outfit, switch to regular third person and close other menus. Press **F8** to edit a part while the game keeps running. Hold **Compare** to see the original. **Reset** clears one part. **Save** applies all changes, then make an in-game save to persist them in the companion `.skse` file. F8, Esc or × discards the current edits.

Close any dropdown and move the pointer **outside the panel**. Hold the left mouse button and drag horizontally to orbit the character or vertically to tilt the camera. Scroll up to zoom in and down to zoom out. Release the left button and **middle-click** to restore the opening view and keep your edits.

The camera stays still while you drag sliders or scroll through dropdowns. Closing the panel restores the view. Your character keeps facing the same direction. The existing `MouseSpeed` and `InvertMouseY` settings also affect camera drags. Game settings, collisions and camera mods can limit zoom.

Add loose PNG or DDS textures under `Data/textures/ColorForge/Live`, click **Refresh** and use **Match _n** to pair a normal. **Keep folds** overlays a pattern. **Replace** uses the new color and normal direction at full strength. Both preserve original outfit coverage. Identical items share the look. Only supported vanilla-style lighting on the player's third-person equipment is targeted. Skin, hair and True PBR are excluded.

Tests use offscreen D3D11 rendering and simulated equipment and camera state. Actual in-game behavior remains unverified. Use a separate save to check the controls, view restoration and compatibility with your camera mods.

<a id="build"></a>
## 构建与测试

Windows x64 建议用 Visual Studio 2022 的 C++ 桌面工作负载、Windows SDK 和 CMake 3.24 或更新版。在本目录运行以下命令。首次配置会下载并校验固定版本 Dear ImGui。离线环境可指定 `-DFETCHCONTENT_SOURCE_DIR_IMGUI=<本地 v1.91.9b 目录>`。Python 3.10+ 仅用于打包、桌面版对照测试和可选的资源再生成。

```powershell
cmake -S . -B build -G "Visual Studio 17 2022" -A x64 -DBUILD_TESTING=ON
cmake --build build --config Release --parallel
ctest --test-dir build -C Release --output-on-failure
cmake --install build --config Release --prefix stage
python tools/package.py stage ColorForge-Live-0.1.1-SE-1.5.97.zip
```

请使用单独且干净的 stage 目录。打包脚本对照清单检查安装树、资源、架构、入口与版本，生成 Data 相对路径的 ZIP 并打印 SHA-256。打包过程不需要游戏文件。

Linux 或 macOS 上可构建与运行平台无关的核心与界面测试。若有地址库文件，可在配置时加 `-DADDRESS_LIBRARY=/path/to/version-1-5-97-0.bin`。Windows DLL 也可通过 MinGW-w64 x86-64 的 POSIX 线程工具链交叉编译，使用 CMake 的 `CMAKE_TOOLCHAIN_FILE`。跨平台运行 Windows 测试时需要可用的 D3D11、WIC、D3DCompiler_47 及窗口环境。

```sh
cmake -S . -B build-native -DCMAKE_BUILD_TYPE=Release
cmake --build build-native --parallel
ctest --test-dir build-native --output-on-failure
```

- `src/plugin.cpp` 与 `include/skse.hpp` 实现 2.0.20 入口和事件接入。`scene/` 封装 1.5.97 的装备布局、第三人称镜头和引擎资源管理。
- `src/runtime.cpp` 协调编辑、渲染和游戏主线程。`src/wardrobe.cpp` 区分草稿和已应用外观，明确编码存档记录。
- `gpu/` 用 D3D11 计算着色器生成底色和法线。`src/textures.cpp` 在后台读取和解码自定义文件，调用线程完成资源上传。
- `editor/` 绘制面板。`cmake/dx11.cmake` 只在构建目录加固固定版本的 DX11 后端，处理设备和资源创建失败。
- `tools/prepare_fonts.py` 用 fontTools 从 Noto Sans CJK 的 Regular、Bold TTC 生成随包提供的字体子集。`tools/prepare_fabrics.py` 用 NumPy 和 Pillow 重建四对原创纹理。相关许可见 [NOTICE](assets/SKSE/Plugins/ColorForgeLive/NOTICE.txt)。

### 实机验证清单

离屏测试不能替代游戏引擎、其他 SKSE 插件和显卡驱动的实际组合验证。建议按以下顺序在测试存档检查。

- [ ] 在日志中确认已加载并出现 Ready。主菜单、背包和控制台中按 F8 不打开编辑器。
- [ ] 进入第三人称，给一件普通服装试色。对比原貌，取消后检查其他部件以及同款 NPC 装备没有变化。
- [ ] 记下角色朝向和初始视角。试色后在面板外左右环绕、上下俯仰、滚轮拉近拉远。松开左键再点中键，确认视角复位、朝向不变、草稿保留。
- [ ] 从面板内拖动滑块到面板外，滚动下拉列表，确认镜头不动。分别在调整视角后保存、取消，确认关闭面板时均恢复初始视角。
- [ ] 在第一人称下打开面板，确认不会强制切换镜头。回到普通第三人称后重新打开，检查近墙缩放和离开墙面后的视距。
- [ ] 试用两种纹理模式，确认透明轮廓、法线朝向和高光，检查非方形贴图及连续拖动时的帧率。
- [ ] 点击保存，换装再穿回，存档并重启游戏读档。切到另一个存档检查隔离，再还原并存档。
- [ ] 拖动时切出游戏，返回后确认视角和键鼠恢复正常。最后以常用的镜头、ENB、物理和界面插件组合复测。
