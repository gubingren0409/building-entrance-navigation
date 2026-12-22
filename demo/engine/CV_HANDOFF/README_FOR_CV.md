# 请交付什么

课程演示新增 [MassGIS 索引](massgis.json)，与历史图分开校验。U4_MA23、U5_MA23 只接受原图 edge_xy 坐标的 entrance_region 框，必须附带正确的建筑 ID 与 PNG 摘要。使用 [Colab 笔记本和本地模型](../../../cv/README.md) 可直接生成文件。下述点输入和模型空间示例仅针对旧图。

**首选同一原始俯瞰图上的 entrance_region 检测框**，使用 bbox_xyxy 和 edge_xy。保留模型真实预测的区域范围、原始图像宽高、image_id、image_sha256、building_id、prediction_id 与置信度。框中心不能替代门位。未检出时提交 predictions 为空数组的有效 JSON。

|输入类别|含义与限制|
|---|---|
|entrance_region|入口候选区域。程序结合建筑外墙分析，可能只输出区域或拒绝。|
|door_point|明确的门位假设。当前距外墙必须不超过 1e-7 米，仍须满足接网与权限条件。U5 的 [322,128] 距墙约 6.42 厘米，位于楼内而被拒绝。|
|entrance_region_center|区域中心。仅作区域线索，不生成到门路线。|
|approach_point|门前道路接近点。接通后只代表可到该点。示例距墙约 12.55 米。|

1.6 米仅是有通行证据时的接线限制，不能当作 CV 定位误差容限。不要将门位改标成接近点以求接通。程序不把输入点自动吸附到登记门。

请用已和我们确认过的同一张原图做预测。优先交付一个 UTF-8 JSON 和一份简短说明，写清模型版本、运行日期、图像来源及文件身份、类别含义、置信度定义、预处理方法和是否允许课程演示。若不是同一张，另附有使用授权的原图与定位资料，不能只换 image_id。

复制 [原图框](example_bbox.json)、[点](example_point.json)、[多个候选](example_multiple.json) 或 [未检出](example_empty.json) 的结构，替换成自己实际的输出。示例是历史回放或工程控制，不能用作真实模型数据。门位点填 door_point，门前接近点用 approach_point，区域中心用 entrance_region_center，不确定填 unknown。框为 entrance_region。没有结果用空数组。可以提供 version 字段名 model_version。

坐标从原图左上边界算，x 向右、y 向下，框为左、上、右、下。不要换成经纬度。若只保留模型输入坐标，请参照 [含变换示例](example_model_input.json) 和 [影像索引](IMAGE_INDEX.json)。图像摘要指索引中的 PNG。若只知道原图文件名，请先和我们确认版本，不要擅自沿用另一图的摘要。

本目录可单独复制。Python 3.12 安装 jsonschema 后在此目录运行 `python validate_prediction.py example_bbox.json`。出现 OK 只代表接口可读取。最终版 YOLO11n 已接入 MassGIS 航片，见[训练记录和接入说明](../../../cv/final/README.md)。人工框使用独立来源 MANUAL 和空置信度。未含受限影像。
