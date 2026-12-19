# 演示样例资产（T-170 / T-32）

这些是**合成样例**，仅用于演示上传格式与 UI 流程，不是真实餐盘照片/真实语音，不能用来证明识别准确率。

- `sample-meal.png`：320×240 的抽象餐盘示意图（番茄块、炒蛋、葱花三个色块）。
- `sample-voice.wav`：16 kHz 单声道 1 秒 440 Hz 正弦音，只验证 WAV 上传格式。
- 重新生成：`.\.venv\Scripts\python.exe scripts\make_demo_assets.py`
- 用法：在 `/ui/progress` 的拍照记餐文件框选择 `sample-meal.png`；`sample-voice.wav` 可用于 WAV 相关接口的格式演示（需要本机语音引擎才能真实转写，未做真实识别验收）。
