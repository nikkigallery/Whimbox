# 特征图制作工具

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m whimbox.dev_tool.feature_studio --name IconMyFeature
```

也可以用已有截图启动：

```powershell
.\.venv\Scripts\python.exe -m whimbox.dev_tool.feature_studio --image tools\snapshot\example.png
```

窗口快捷键：`C` 截取游戏并保存原图，`R` 框选目标，`H` HSV 阈值，`G` 灰度阈值，`N` 不过滤，`S` 保存特征，`T` 用新截图测试匹配度，`Q` 退出。框选时按 Enter 确认、Esc 取消。调节 `Thresholds` 窗口中的滑块，白色预览表示保留像素。

框选窗口可以拖大或最大化。用鼠标滚轮在指针处放大、缩小，也可以按 `+` / `-` 缩放；右键拖动平移视图，按 `0` 恢复全图。用左键拖动框选，保存仍使用原图的像素坐标。

特征 PNG 默认保存到 `whimbox/assets/imgs/Windows/UI`，原始截图保存到 `tools/snapshot`。支持项目截图接口归一化后的 1920×1080（16:9）或 1920×1200（16:10）截图；工具不会覆盖同名文件。保存时会在终端打印建议的 `ImgIcon(...)` 定义，请将它加入 `whimbox/ui/ui_assets.py`，并根据特征位置选择合适的 `anchor`。输出目录可以用 `--output-dir` 调整。

框选后无需保存就能测试。每按一次 `T`，工具都会用当前框选、模式和滑块参数生成内存模板，并截取当前游戏画面，使用项目现有的 `ImgIcon` 和 `similar_img` 算法计算匹配度。可以切换游戏场景或调整阈值后重复测试；测试不会替换编辑用的原图，也不会写入文件。

若需要手动重建图片索引，可运行 `python -m whimbox.dev_tool.asset_index_generator`；通常 `ImgIcon` 找不到索引项时也会搜索资源目录。
