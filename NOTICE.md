# 数据来源与权利边界

课程组内部协作项目，未对自研应用代码授予开源许可。第三方组件和数据保留各自的权利与义务。

## 地图及路由

© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)。OpenStreetMap 数据及本项目基于它整理的派生数据库按 [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。库内提供可机器读取的对应数据，保留此声明、来源和许可证链接。展示地图或路线请保留署名。不得给这些数据库附加与 ODbL 冲突的条款。公开使用派生数据库或对应成果前应落实同许可和数据库或变更集提供义务。

2026 年 12 月的项目快照来自 [OSM API 固定范围](https://api.openstreetmap.org/api/0.6/map.json?bbox=-71.119,42.372,-71.115,42.375)。实时 API 会变化。demo/engine 下 data/U_osm.json 和 U.osm 已移除编辑账号、联系信息与无关备注等。XML 供血缘核对，JSON 供矢量地图与空间处理。data/results、masked、plan、请求、模拟控制、上海回归与路线中的 OSM 派生数据遵循上述许可。人工遮蔽和实验路径不代表最新实况。

JFK 内陆步道接入使用独立的 [OSM JFK 快照范围](https://api.openstreetmap.org/api/0.6/map?bbox=-71.1240,42.3686,-71.1165,42.3750)。实验包的 `jfk_connector` 保存来源收据、快照及可读的派生接入数据，许可仍为 ODbL 1.0。现场通行与无障碍条件单独核验。

`demo/engine/harvard_yard_perimeter.json` 来自 [OSM Harvard Yard 关系 17336107](https://www.openstreetmap.org/relation/17336107) 的固定 [API 记录](https://api.openstreetmap.org/api/0.6/relation/17336107/full.json)。项目只保留了元素几何与成员引用。该范围用于检查街侧的路线穿越，适用 ODbL 1.0。内部带台阶路线由 [Harvard Campus Map 步行服务](https://mapprod.cadm.harvard.edu/server/rest/services/routing/route_pedestrian_hu/NAServer/Route) 恢复并核验，校方原始返回及坐标留在本地，公开查阅未核实再分发权利。

使用本地 [Project OSRM](https://github.com/Project-OSRM/osrm-backend) 的 foot 配置计算并冻结响应。仅包含请求、结果和裁减后的来源记录，不含 OSRM 二进制或源代码。[引擎许可](https://github.com/Project-OSRM/osrm-backend/blob/master/LICENSE.TXT) 与地图许可分别适用。加工前 XML 摘要保留在 data/osrm/run.json 的 original_xml_sha256。未重新求解前段。

## 影像与模拟

历史原图参考 USDA NAIP 2023，由 [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/dataset/naip) 取得。本库仅含其尺寸、标识、网格参数、摘要和开发控制输入，无历史影像像素。未授予历史原图分发或训练权限。历史 AI 区域回放、合成扰动与地图反算控制仅供工程验证。独立测试集和参考答案另存。

新增 CV 使用 [MassGIS 2023 公开航片](https://www.mass.gov/info-details/massgis-data-2023-aerial-imagery)。署名 MassGIS (Bureau of Geographic Information), Commonwealth of Massachusetts EOTSS。本分支随附两张导航航片、三张训练样例、两张验证拼图和最终版 YOLO11n 的运行文件，供课程组内部演示。完整数据集、早期模型和运行会话未纳入。Colab 训练使用 [Ultralytics](https://www.ultralytics.com/license) 及其预训练权重。随附 best.pt 的元数据标注 AGPL-3.0。保留来源与许可说明，使用和分发时遵循相应许可。

Lamont Library 航片取自 MassGIS 2023, Bureau of Geographic Information, Commonwealth of Massachusetts EOTSS，图幅 19TCG255920，窗口 (1675,628,960,960)。地图与路网 © OpenStreetMap contributors，ODbL 1.0，OSRM foot 本地计算。仅限课程内部演示，建筑通行条件以现场为准。

Widener Library 的 Massachusetts Avenue 入口照片由 giggel 于 2015 年 10 月 28 日拍摄。项目保存 Wikimedia Commons JPEG 原图，网页按比例显示。照片的许可为 CC BY 3.0。[图片与署名](https://commons.wikimedia.org/wiki/File:Cambridge_-_USA_-_Harvard_University_-_Harry_Elkins_Widener_Memorial_Library_-_panoramio.jpg) · [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)

Houghton 东侧主入口和 Lamont Quincy Street 立面照片由 Ajay Suresh 拍摄，许可为 CC BY 4.0。两张文件均为 Wikimedia Commons 提供的原样 960 像素缩略图。Lamont 图用于识别接近区域。[Houghton 原图与署名](https://commons.wikimedia.org/wiki/File:Houghton_Library_-_Harvard_University_(54941110594).jpg) · [Lamont 原图与署名](https://commons.wikimedia.org/wiki/File:Lamont_Library_-_Harvard_University_(54940853636).jpg) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

Lamont 正面入口近景由 John Phelan 于 2012 年 2 月 26 日拍摄。应用使用 Wikimedia Commons 提供的原样 960 像素缩略图，许可为 CC BY-SA 3.0。近景用于识别门楣和门组。[图片与署名](https://commons.wikimedia.org/wiki/File:Lamont_Library,_Cambridge_MA.jpg) · [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)

Widener 北侧主入口照片由 Phoebe Barghouty 拍摄，许可为 CC BY-SA 3.0。项目使用 Wikimedia Commons 提供的原样 330 像素缩略图。[Widener 北侧原图与署名](https://commons.wikimedia.org/wiki/File:Widener_Library_front.jpg) · [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)

## 哈佛庭院教学楼入口与实景

八栋建筑的航片取自 [MassGIS 2023 Aerial Imagery](https://www.mass.gov/info-details/massgis-data-2023-aerial-imagery)，署名 MassGIS (Bureau of Geographic Information), Commonwealth of Massachusetts EOTSS。原始瓦片、像素窗口及校验值见 `demo/guide_scenes/index.json`。正射影像用于入口位置匹配，无法显示当前门禁。

门点及步行路网来自项目中的 OpenStreetMap 数据，© OpenStreetMap contributors，遵循 [ODbL](https://www.openstreetmap.org/copyright)。门点用于室外导航，不表示楼内开放或具有进入权限。

- [塞弗楼西门](https://commons.wikimedia.org/wiki/File:Sever_Hall_%28Harvard_University%29_-_west_facade_entry.JPG) 和 [大学礼堂东侧](https://commons.wikimedia.org/wiki/File:University_Hall_%28Harvard_University%29_-_east_facade.JPG) 由 Daderot 拍摄，使用原图，许可为 [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)。
- [塞弗楼东门](https://commons.wikimedia.org/wiki/File:Sever_Hall_east_entrance_bay_and_carved_brick_panels,_Harvard_University,_Cambridge,_Massachusetts.jpg) 由 Z3lvs 拍摄，使用原图，采用 [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)。
- [哈佛大厅](https://commons.wikimedia.org/wiki/File:Harvard_Hall_-_Harvard_University_%2854940854016%29.jpg) 由 Ajay Suresh 拍摄，使用 Wikimedia Commons 提供的 1280 像素缩略图，许可为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。

- [马修斯楼](https://commons.wikimedia.org/wiki/File:Matthews_Hall,_Harvard.jpg)，6SN7，[CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)，原图。
- [斯特劳斯楼](https://commons.wikimedia.org/wiki/File:Straus_Hall_-_Harvard_University_-_DSC09306.JPG)，Daderot，[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)，原图。
- 莱曼楼 lehman-facade.jpg 仅由安装脚本在本地获取，来源为 [Harvard Griffin GSAS Student Center](https://gsas.harvard.edu/student-center) 官网提供的建筑实景，用于本地教学演示。未核实再发布许可，请勿随应用对外发布。

统一导航使用的校园查询地址、摘要和历史事件来源见 `demo/guide_data/`。校方 GIS 原始回复、校内连接和步道图层由安装脚本向原始服务取回，仅供本地核对。随库提供的 Brattle、JFK 街道路网派生数据保留 OSM 署名及 ODbL 1.0 条款。六条公告测试输入为带来源的节选，时间与通行以发布方最新信息为准。
