# 门径 · 航片入口检测

## 最终版 · 50 张航片

[点击查看训练记录、Demo 操作和安装步骤](final/README.md)。最终版的本机推理和 Colab 回放均已接入。按[项目首页](../README.md)安装即可运行最终版，无需执行下方早期实验及数据准备步骤。

## YOLO11n 第一版

解压此次 Colab 的 `entrance-results.zip` 至 `demo/local/yolo-v1`，使 `best.pt`、`training.json`、两处场景的 JSON 和 raw.json 位于同一层。项目还需要 `demo/local/massgis` 中的原始 PNG。重启服务，在“导航模式”选择 **YOLO11n v1 · Colab 结果**。服务核对模型与影像摘要，逐个比对原生检测框、类别、分数和导入文件。点击“查看俯瞰图”核对航片，点击“结果详情”查看实际接网判断。任何一个文件不匹配时暂停对应场景的导入。

第一版使用 20 张训练图、67 个框，4 张验证图、7 个框。训练在第 24 轮停止，日志中最高 mAP50 为 0.00134，最高 mAP50–95 为 0.00068，出现在不同轮次。C1 北侧持证可走台阶时，U5 的 5 个候选均为 REJECTED。U4 的 3 个候选中 2 个被拒绝，1 个为 REGION_ONLY。两处都未生成后续路线。样本量很小，验证指标和开发样本不能代表实际导航准确率。

在有上述文件的 Windows 电脑上，可从仓库根目录配置独立 CPU 环境。以下命令适用于本次权重，要求 uv 和已有导航环境。验证通过后重新启动服务，选择 **YOLO11n v1 · 本机推理**。推理在独立进程执行，各次原始输出和日志放在 `demo/sessions` 对应会话中。网页不接受上传模型，只允许在本机执行与本次已检查摘要匹配的权重。勿加载不受信任的 PT 文件。

```powershell
uv venv --python .venv/Scripts/python.exe demo/local/yolo-env
uv pip install --python demo/local/yolo-env/Scripts/python.exe "ultralytics==8.4.251" --torch-backend cpu
.\.venv\Scripts\python.exe -B -m cv.colab_results
```

## 第二版小样本实验

解压 `entrance-results-v2.zip` 至 `demo/local/yolo-v2`，目录结构与第一版相同。已有上述推理环境时执行 `.\.venv\Scripts\python.exe -B -m cv.colab_results --version v2`，重启服务。选择 **YOLO11n v2 · 本机推理** 或 **YOLO11n v2 · Colab 结果**。本机推理按版本使用不同输入尺寸。两版分别校验权重摘要、训练记录、原图、推理参数和逐框结果，互不替代。服务只允许已登记的权重进入推理进程。

第二版跑了 107 轮。第 38 轮的 mAP50 最高，为 20.797%。第 67 轮 mAP50–95 最高，为 10.057%，当轮 mAP50 为 17.624%。日志峰值和实际部署阈值下的检测表现分别报告。Colab 第二版使用 Ultralytics 8.4.252，本机使用 8.4.251，两处导航预测坐标最大差异小于 0.001 像素。

本机用各自的 best.pt 在同一组 4 张验证图上单张推理。置信度阈值为 0.25，NMS IoU 为 0.5，按置信度从高到低与未匹配的标注框一对一匹配，IoU 至少 0.5。第一版的 59 个框均未匹配，第二版 7 个框匹配 1 个，另有 6 个标注未检出。验证集只有 7 个候选标注，未经过实地核验。U5 第二版唯一候选被空间检查拒绝，U4 未检出，均未生成补走路线。

在 Colab 中运行 [entrance-v2.ipynb](entrance-v2.ipynb)，上传原始 `entrance-v1.zip`，包含 `entrances-all.zip` 和 `navigation.zip`。该实验核对相同数据划分，从预训练权重开始，输入和推理均为 960，冻结前 10 层，使用 AdamW，batch 和 nbs 都为 4，关闭 Mosaic，最多 150 轮。下载 `entrance-results-v2.zip` 后单独保存，通过“导入外部 JSON”对比同场景结果。保留第一版文件。修改训练或推理脚本后，运行 `python cv/make_notebook.py --v2` 重新生成此笔记本。

## 先看本地演示

本机已经准备好图像和轻量模型。启动根目录的 `start.cmd`，选 U5、北侧、C1、持证且可走台阶，把导航模式切换为 **本地 CV · 航片匹配**。点击“查看俯瞰图”，黄色是原始候选，绿色是接入路网的候选。查看“结果详情”可核对模型版本、每个候选及其几何判断。没有模型或匹配图像时该选项禁用。重建资源后重启服务。

本地模型使用 [seed.json](seed.json) 中从 4 张训练图目视初选的 5 个疑似人行入口和 12 个背景窗口。未经现场或人工复核，不能作为真值。模型把灰度图块压到 12×12，去均值、归一化后做旋转和翻转扩充，用最近邻余弦相似度比较正负样本。在完整航片上以三种尺寸滑窗，抑制重叠框后最多保留 8 个。分数是正样本相似度，不能当作正确率。模型不读取门位、路网或参考框，地图在预测完成后才参与筛选。

实测 U5 的 8 个预测中只有 1 个接入路网，其余含屋顶、阴影等误检。U5 北侧在 C1 下需补走 102.23 米，直达 60.88 米。C2 未生成路线，U4 结果有歧义。两处都是开发场景，不能据此报告独立精度。持证、能走台阶且仅到室外是演示假设。

## 交给标注者

1. 在 [Roboflow](https://app.roboflow.com/) 建 Object Detection 项目。只设一个类别 `entrance_region`。数据在 `demo/local/massgis`。分别上传 `train.zip`（40 张）和 `valid.zip`（10 张），分别分配至 Train 和 Valid。也可选取对应目录里的 JPG。保留文件名，按原航片分组，不要随机重分。不要上传 `navigation.zip`、代码、会话、原始模型或旧版受限素材。
2. 先试标 5 张，统一口径后再继续。寻找建筑边缘与人行道相接的台阶、门廊、明显的铺装连接。**框要同时覆盖入口侧的一小段外墙和门前人行接近区**。按可见结构贴边框选，不能只框路面、整栋楼或一个像素。多个人行入口分开框，同图中明确可见的入口都标。
3. 例如 `19TCG255935_20_8020.jpg` 右侧长楼朝下的门廊和连向弯路的短人行道可优先复核。停车位、车库、车辆出入口、普通路口和屋顶天窗不标。确认没有目标的图留为背景。遮挡严重或语义不清的图先跳过，不要把疑似漏标图当负样本。基线的少量样本只用来演示，不要直接当完整标注。
4. 生成版本时保留分组与长宽比，避免拉伸、裁剪和平台端增强。模型训练时会自行缩放和增强。按 [导出说明](https://docs.roboflow.com/datasets/versions/dataset-versions/exporting-data) 选择 YOLOv8 Object Detection 格式下载 ZIP，包含 data.yaml、train 和 valid 的 images/labels。检查背景图有对应空 txt，类别名完全匹配。若发现同一栋楼跨图或跨分组，保留一侧。

## 用 Colab 训练和导回

打开 [Google Colab](https://colab.research.google.com/)，上传 [entrance_colab.ipynb](entrance_colab.ipynb)，选 GPU 运行时，按顺序执行。出现文件选择框时，同时选择 **Roboflow 导出 ZIP** 和 **navigation.zip**。无需上传私有仓库或填写 API Key。后者仅供推理，包含两张校验过的 PNG 和地理索引。笔记本检查标注、原图身份和重复样本，用 [YOLO11n](https://docs.ultralytics.com/models/yolo11/) 预训练权重微调，默认 640 像素、batch 8、最多 50 轮，显存不足可把 batch 改为 4。

下载并解压 `entrance-results.zip`。保留 best.pt、训练配置、results.csv、training.json 和 *.raw.json。网页选择相同建筑和 C1，入口来源选 **导入外部 JSON**，打开 U5.json 或 U4.json。不要选择 raw.json。该路径读取 YOLO 实际结果，本地 CV 选项仍使用轻量模型。空结果保存为空数组，运行错误单独记录在 raw.json，不能回退成历史框。外部结果标为 EXTERNAL_UNVERIFIED。

本地已有自行训练、可信的 best.pt 时，可在单独的 CV 环境安装 ultralytics 和 Pillow，运行 `python cv/predict.py best.pt output/yolo_run_1`。每次用新输出目录。若改动 train.py、predict.py 或航片索引，运行 `python cv/make_notebook.py` 重新生成笔记本。

## 数据来源和复现

影像来自 [MassGIS 2023 正射航片](https://www.mass.gov/info-details/massgis-data-2023-aerial-imagery)，每像素 15 厘米。署名为 MassGIS (Bureau of Geographic Information), Commonwealth of Massachusetts EOTSS。按 [使用说明](https://www.mass.gov/info-details/massgis-frequently-asked-questions) 保留来源。地图 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)。本分支跟踪最终版演示所需的 16 个运行文件。demo/local 下的其他模型、原始图幅、完整训练集、虚拟环境和运行会话仍然排除在提交之外。

换电脑时先按根目录 README 安装导航环境。已有 `cv-demo.zip` 时解压到仓库根目录即可恢复本地模型和两张图。若从头准备，在根目录 PowerShell 执行以下命令，需 Python 3.12，安装图像处理依赖与导航环境分开。

```powershell
New-Item -ItemType Directory -Force demo/local
.\.venv\Scripts\python.exe -m venv demo/local/geo
.\demo\local\geo\Scripts\python.exe -m pip install rasterio==1.5.2 pillow==13.0.0 numpy==2.5.5
$base = "https://s3.us-east-1.amazonaws.com/download.massgis.digital.mass.gov/images/coq2023_15cm_jp2"
foreach ($tile in "19TCG255920","19TCG255935","19TCG240920") {
    Invoke-WebRequest "$base/$tile.zip" -OutFile "demo/local/$tile.zip"
}
.\demo\local\geo\Scripts\python.exe -B cv/prepare.py
.\.venv\Scripts\python.exe -B -m cv.baseline
.\.venv\Scripts\python.exe -B -m unittest cv.test_cv -v
```

prepare.py 校验三个源 ZIP 摘要。训练、验证和推理分别来自 255935、240920、255920 三个独立图幅。U4_MA23 和 U5_MA23 保持原场景 EPSG:26919 范围，宽高各为历史图的两倍，使用独立影像 ID 与 PNG 摘要。若不同平台重新编码产生不同摘要，使用已配对的导航包和索引，不能把任意图片改名代用。
