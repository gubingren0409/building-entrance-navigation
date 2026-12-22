# 数据来源与权利边界

课程组内部协作项目，未对自研应用代码授予开源许可。第三方组件和数据保留各自的权利与义务。

## 地图及路由

© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)。OpenStreetMap 数据及本项目基于它整理的派生数据库按 [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。库内提供可机器读取的对应数据，保留此声明、来源和许可证链接。展示地图或路线请保留署名。不得给这些数据库附加与 ODbL 冲突的条款。公开使用派生数据库或对应成果前应落实同许可和数据库或变更集提供义务。

2026 年 12 月的项目快照来自 [OSM API 固定范围](https://api.openstreetmap.org/api/0.6/map.json?bbox=-71.119,42.372,-71.115,42.375)。实时 API 会变化。demo/engine 下 data/U_osm.json 和 U.osm 已移除编辑账号、联系信息与无关备注等。XML 供血缘核对，JSON 供矢量地图与空间处理。data/results、masked、plan、请求、模拟控制、上海回归与路线中的 OSM 派生数据遵循上述许可。人工遮蔽和实验路径不代表最新实况。

使用本地 [Project OSRM](https://github.com/Project-OSRM/osrm-backend) 的 foot 配置计算并冻结响应。仅包含请求、结果和裁减后的来源记录，不含 OSRM 二进制或源代码。[引擎许可](https://github.com/Project-OSRM/osrm-backend/blob/master/LICENSE.TXT) 与地图许可分别适用。加工前 XML 摘要保留在 data/osrm/run.json 的 original_xml_sha256。未重新求解前段。

## 影像与模拟

历史原图参考 USDA NAIP 2023，由 [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/dataset/naip) 取得。本库仅含其尺寸、标识、网格参数、摘要和开发控制输入，无历史影像像素。未授予历史原图分发或训练权限。历史 AI 区域回放、合成扰动与地图反算控制仅供工程验证。独立测试集和参考答案另存。

新增 CV 使用 [MassGIS 2023 公开航片](https://www.mass.gov/info-details/massgis-data-2023-aerial-imagery)。署名 MassGIS (Bureau of Geographic Information), Commonwealth of Massachusetts EOTSS。本分支随附两张导航航片、三张训练样例、两张验证拼图和最终版 YOLO11n 的运行文件，供课程组内部演示。完整数据集、早期模型和运行会话未纳入。Colab 训练使用 [Ultralytics](https://www.ultralytics.com/license) 及其预训练权重。随附 best.pt 的元数据标注 AGPL-3.0。保留来源与许可说明，使用和分发时遵循相应许可。

Lamont Library 航片取自 MassGIS 2023, Bureau of Geographic Information, Commonwealth of Massachusetts EOTSS，图幅 19TCG255920，窗口 (1675,628,960,960)。地图与路网 © OpenStreetMap contributors，ODbL 1.0，OSRM foot 本地计算。仅限课程内部演示，建筑通行条件以现场为准。
