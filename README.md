# NeuTTS 音色工作室

桌面工具，用官方 NeuTTS Mini 1 离线制作或载入普通话 `.mtv` 音色、试听新正文、分析音色特点，并导出阅读器兼容 ZIP。项目文件可以保存男女声、角色标签和分析结果。

## 运行

建议使用 Python 3.12。安装依赖后启动桌面界面。

```sh
python -m pip install -r requirements.txt
python studio.py
```

默认由官方 Python 包从 [Hugging Face 模型页](https://huggingface.co/neuphonic/neutts-mini-1) 获取模型。首次使用需接受模型条款并在本机登录 Hugging Face。也可以在界面选择已有的本地模型目录，目录应包含 `neutts-backbone-q8_0.gguf`、`neutts-decoder-q8_0.gguf` 和 `neutts-voice-encoder-q8_0.gguf`。本地模型路径支持断网运行，应用创建引擎时关闭 NeuTTS 遥测。

## 制作与试听

1. 选择参考录音或已有的 `.mtv`，填写参考录音的原话。建议选取约 5–8 秒的清楚独白。
2. 点「制作或载入音色」。编辑试听文案后，点「合成并试听」听新句子。
3. 点「分析音色」。工作室用固定普通话样文测量基频中位数、每秒字数、RMS 响度和亮度代理指标；可以手动标注声音类型和角色标签。
4. 用「保存项目」保存音色与标签，或用「导出阅读器 ZIP」导出同名的 `.mtv` 和 UTF-8 `.txt`。阅读器的导入格式只有这两个文件，因此项目标签和分析结果保存在 `.nvstudio`，不随阅读器 ZIP 导入。

## 桌面打包

在目标平台执行以下命令。macOS 生成 `.app`，Windows 和 Linux 生成各自的程序目录。跨平台依赖采用官方 NeuTTS Python 包供给的本机运行库。请在 Apple Silicon Mac、64 位 Windows 或支持 NeuTTS 的 Linux 环境分别构建与验证。

```sh
python -m pip install -r requirements.txt pyinstaller
python build_desktop.py
```

模型按需取得或由用户从本机选择。仓库和构建脚本不收录模型、私人录音、克隆音色或生成的音频。

## 许可

项目自有代码及文档适用 [LICENSE](LICENSE)。[NeuTTS](https://github.com/neuphonic/neutts) 及模型、[Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) 和其他依赖保持各自许可。
