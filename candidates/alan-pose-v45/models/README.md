# 本地预训练 Re-ID 模型

`osnet_x0_25_msmt17.onnx` 为作者发布的 OSNet x0.25、MSMT17 预训练人物外观模型，输出 512 维 embedding；不是根据骨骼、跟踪 ID 或随机权重生成身份。原分类头在 eval 导出时不参与前向。模型大小 891,014 bytes，完整 SHA-256、固定权重 revision、来源、预处理与工具版本见 `manifest.json`。保留上游 `OSNet-LICENSE`（MIT）；权重仓库卡片未另列专有许可。

官方来源：[deep-person-reid](https://github.com/KaiyangZhou/deep-person-reid)、[作者模型仓库](https://huggingface.co/kaiyangzhou/osnet)。原 9.3 MB checkpoint 只用于本机隔离导出工具，运行时仅需 ONNX、已有 OpenCV 与 NumPy，不需要 Torch、ONNX Runtime、云服务或上传摄像头画面。

输入：人物包围框 BGR crop → resize 128×256 → RGB → float32 /255 → 按 channel 减 `[0.485,0.456,0.406]`、除 `[0.229,0.224,0.225]` → `[1,3,256,128]`。输出 `[1,512]`，应先 L2 normalize 再比较 cosine，并结合多帧、质量、陌生人阈值和第一/第二候选 margin。阈值需在实际场地标定；同款服装、遮挡、换衣及时间跨度均可能使外观 Re-ID 失效，低置信度必须保持匿名。

可复现前向检查（不会打开摄像头）：

```bash
python3 models/verify_model.py models/osnet_x0_25_msmt17.onnx
```

Mac OpenCV 5.0.0 单线程真实 CPU 前向：6 次计时中位 17.72 ms，最大 19.46 ms；输入扰动引起 embedding 改变。Torch 2.14.0 与 OpenCV 最大绝对误差 6.58e-5，`allclose(atol=1e-4,rtol=1e-4)` PASS，ONNX checker PASS。以上是合成张量的模型执行与数值验证，不代表真人识别准确率、RDK 耗时或生产 FPS。

RDK OpenCV 4.11.0 已只读确认，但模型传输前 SSH 超时，因此 RDK 模型前向、真实多人/陌生人/跨时身份准确率为 **NOT TESTED**。未在 RDK 安装依赖、替换生产模型或切换服务。证据位于 `validation/2026-10-28-pose-v45/model-*`。
