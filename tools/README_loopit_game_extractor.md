# Loopit Game Extractor 使用说明

这个工具用于把 Loopit App 里的 WebView 小游戏资源提取到本地，方便你学习网页游戏的代码结构、资源组织和交互写法。

## 图形界面用法

先在模拟器里打开 Loopit，刷到你想看的小游戏，并等游戏画面完整加载出来。

然后在 `E:\Desktop\cn\test` 里运行：

```powershell
python tools\loopit_game_extractor_gui.py
```

界面里主要看这几个地方：

- `ADB`：默认是 `E:\MuMuPlayer\nx_main\adb.exe`，如果你的 MuMu 安装路径不同，点“选择/检测”重新选择。
- `设备 Serial`：默认是 `127.0.0.1:16384`。不确定的话点这一行的“选择/检测”，它会执行 `adb devices` 并自动选一个在线设备。
- `App 数据目录`：临时保存从模拟器拉下来的 App 缓存。
- `游戏输出目录`：最终提取出来的小游戏 HTML、JS、CSS、图片、音频会放在这里。

最常用按钮：

```text
一键提取当前模拟器游戏
```

它会自动执行：

1. 从模拟器拉取 Loopit 的 WebView 缓存和本地数据。
2. 从缓存里找小游戏 `index.html` 地址。
3. 下载对应的 `dist` 目录资源。
4. 生成本地预览首页。
5. 自动打开浏览器预览。

浏览器打开后，入口通常是：

```text
http://127.0.0.1:8766/
```

点进去某个游戏后，按 `F12` 打开 DevTools，重点看：

```text
workspace/dist/index.html
workspace/dist/assets/index-*.js
workspace/dist/assets/index-*.css
workspace/dist/assets/image/*
workspace/dist/assets/music/*
workspace/dist/assets/sound_effect/*
```

## 命令行用法

如果不想用界面，也可以手动执行。

### 1. 拉取 App 数据

```powershell
python tools\loopit_game_extractor.py pull --adb "E:\MuMuPlayer\nx_main\adb.exe" --serial 127.0.0.1:16384 --out loopit_appdata --clean
```

### 2. 提取小游戏

```powershell
python tools\loopit_game_extractor.py extract --appdata loopit_appdata --out loopit_games
```

### 3. 本地预览

```powershell
python tools\loopit_game_extractor.py serve --out loopit_games --port 8766
```

然后打开：

```text
http://127.0.0.1:8766/
```

## 抓新游戏的流程

每次想看新的游戏：

1. 在模拟器 App 里滑到那个游戏。
2. 等游戏加载完成。
3. 回到工具界面点“一键提取当前模拟器游戏”。
4. 打开输出目录或本地预览页面查看代码。

脚本不会打印 token、cookie、手机号等敏感内容。输出目录里主要是网页小游戏的发布产物，也就是 Vite/React 打包后的 `dist` 文件。
