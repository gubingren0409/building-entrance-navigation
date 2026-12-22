# 建筑入口导航开发上下文

项目解决步行导航到建筑附近后仍需找门的问题。协作者接管应用全栈、视觉、联调与日常维护。负责人保留管理权、关键改动审核和最终验收。先读 README、NOTICE、TAKEOVER 和 RECOVERY。

## 第一次运行

在根目录按 README 创建 Python 3.12 虚拟环境。激活后执行 python -m pip install -r demo/engine/requirements.txt，执行 python -B restore.py 校验随库资源，再执行 python demo/start.py。独立文件校验用 python demo/engine/CV_HANDOFF/validate_prediction.py demo/engine/CV_HANDOFF/example_bbox.json。在 demo/engine 执行 python -B run_all_tests.py ../../baseline_run，使用新目录，不要禁用断言。期望 53 案 214 组。

## 调用链

- demo/start.py 的 Handler、calculate 解析回环请求。demo/web/control.js 管理交互、来源与过期响应，app.js 绘制 EPSG:26919 矢量地图。
- demo/engine 下 main.run 先执行 last_segment，有选中连接才由服务另调 direct_to_entrance。routing.original 校验 data/osrm 本地 OSRM 步行回放。bind_t 从原导航实际末点绑定有向图，solve 检查建筑、障碍、权限、方向、台阶、层级和接线，按实际弧求解计费。禁止补画未计费线段。
- bridge.spatial 调用 CV_HANDOFF 验证器及 map7.decode、xyfn 逆变换和投影。infer.infer 默认 A1，结合外墙与道路末端证据推断。数据在 data、masked、task/inputs，测试夹具在 tests。原导航前段冻结，后段实时计算。
- 已到原终点看 back_m。仅同图、同起点、同权限与目标比较 graph_total_m 和 direct_m，先算差再舍入。无路不得填零。
- D1 原图登记门，C1 人工遮蔽语义保留台阶，C2 另移除直接通路。U4 缺入口标签，NoRoute 只表示原导航无路。U4/U5 均为开发样本。历史 AI 框、人工扰动和接网控制不得用于独立泛化结论。

## 文件合同

外部文件按 file 和 predicted 调用，核对原始字节摘要、影像 ID、尺寸及原图绑定。禁止回退模拟。单图最多 64 项、上传最大 1 MiB。见 CV_HANDOFF/prediction.schema.json 及 README_FOR_CV.md。保留候选 ID、语义、置信度。edge_xy 原点左上，框左上右下。模型空间记录裁剪、实际缩放尺寸、补边和归一化基准。禁止将任意图像套用已有 ID。

entrance_region 为接近区域，框中心非门位。door_point 须贴墙，approach_point 只到接近点。接线半径不是预测误差预算。EXTERNAL_UNVERIFIED 不代表真实性已核实。NO_PREDICTION 未检出，UNKNOWN 未知，INVALID_INPUT 文件无效，REGION_ONLY 仅区域，AMBIGUOUS 存在竞争，INVALID_TARGET 或 REJECTED 为目标拒绝，UNKNOWN_CONNECTION 接驳无依据，UNREACHABLE 无可行路线，ACCESS_DENIED 条件受限。CONTROLLED_DEMO、ZERO 仍需查 attachment 语义。仅室外接近。

## 接管顺序

先提交独立复现 PR，含上传、失败清图及权限回归。视觉端据调查使用 YOLO11s，存在住宅车道或停车带与人行门区语义偏差风险、训练验证重叠、缺结构化预测和独立误差证据。用独立环境复核权重、运行配置、标签、数据拆分和原生结果。禁止将车辆入口改名为人行入口。

再做轻量文件适配，分别验收映射、候选、接网、路线和目标正确性。保留未检出、拒绝、失败及输入版本。不得为演示放宽障碍或通行条件、修改历史期望、移动标签或提交受限素材和运行会话。冻结资源变更须另审差异并全量回归。

GH-5 入口为 /lamont。demo/engine/library.py 复用隔离的 routing 与绑定校验模块，demo/lamont 使用独立摘要。改动后运行 .venv/Scripts/python.exe demo/check_lamont.py runs/lamont；原 U4/U5 仍在 /。不得把登记门用于 C1 推断。
