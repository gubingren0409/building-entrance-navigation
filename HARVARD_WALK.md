# 哈佛校园动态步行导航

[安装与课堂操作](README.md) · [来源和署名](NOTICE.md) · [原项目实验](EXPERIMENT_SUMMARY.md)

## 分支贡献与接口

本次工作从已有的 YOLO11n、OSM 有向步行图、OSRM 历史响应与 Lamont 导航实验出发。保留原模型、历史页面、测试期望和冻结数据。以下内容随 `feature/dynamic-pedestrian-navigation` 集成。

| 功能 | 关键实现 | 约束 |
| --- | --- | --- |
| 入口候选与匹配 | `cv/approach_regions.py`、`demo/engine/harvard_hall_vision.py`、`harvard_approach_evidence.py` | 绑定航片摘要、坐标和外墙。校方步道末端补充候选，未登记点不作导航终点 |
| 公告与时效 | `harvard_live.py`、`harvard_notices.py`、`harvard_advisories.py` | 区分作用对象、交通方式、关闭与恢复。人工粘贴及补充解读为只读提示 |
| 动态路线 | `harvard_navigation.py`、`harvard_graph.py`、`harvard_surveyed_approach.py` | 结合方向、访问条件、预计到达时间和当前有效限制求解。闭馆时允许提示后抵达室外，封闭路段不得穿越 |
| 网页与回放 | `demo/web/guide.js`、`guide-map.js`、`demo/start.py`、`demo/engine/harvard_guide.py` | 区分真实输入、已归档公告和人为设定的演示时钟。回放不修改实时状态 |

统一页的 8 栋建筑为怀德纳、霍顿、莱曼楼、马修斯楼、斯特劳斯楼、塞弗楼、大学礼堂和哈佛大厅。保留的 Lamont 页面使用原项目自己的实验输入。界面按已匹配入口筛选，无法据此估计陌生建筑的命中率。

## 实验摘要

以下为项目历史对照结果，随库回归只验证功能。完整历史归档、外部标注及阶段性研究输入不随应用发布。

### 公告能否落到正确对象

同一篇内动作、目标和作用范围全部一致才计一次匹配。优化增加了馆内房间与整馆的区分、标题继承、并列路段拆分、恢复指代及局部时间绑定。

| 输入 | 初版命中 | 改进后命中 | 改进后输出条数 |
| --- | ---: | ---: | ---: |
| 已分析的 6 篇，10 条声明 | 0/10 | 10/10 | 10 |
| 历史前 30 篇，部分用于开发 | 1/40 | 22/40 | 27 |
| 后 34 篇迁移复算 | 0/42 | 5/42 | 11 |

原 6 篇的错误包含把阅览室关闭绑定到整馆、漏掉并列道路及误解机动车限制。修订后固定样本全部命中，但迁移组仍有大量漏检。对象命中也无法证明日期、路段边界或现场情况正确。案例节选与来源在 [测试输入](demo/guide_data/structured_confirmation_inputs.json)。

### 如何补充入口候选

每栋最多三个候选，距校方参考门 3 米内记为命中。模型权重保持不变。

| 方法 | 原 50 栋，72 个参考门 | 追加 25 栋，33 个参考门 |
| --- | ---: | ---: |
| 影像通道候选 | 11/72 | 9/33 |
| 影像特征重排 | 19/72 | 7/33 |
| 校方步道末端和图像补点 | 27/72 | 17/33 |

原 50 栋上步道配合随机起点等距补点的 200 次均值为 29.2 个，新组为 14.9 个。图像补点的优势并不稳定。旧版完整门级绑定的 1/72 同时要求登记门和路网连接，不能与候选召回直接比较。追加建筑未作为可选终点。

### 重规划速度与代价

对 48 个请求、4 种来源状态进行配对测量，每组 1,152 次。计时涵盖状态读取、位置匹配、求解、通行复核与 JSON 序列化，未包含浏览器绘制与首次构图。以归档事件配合受控馆历和权限回放。

| 实现 | P50 (ms) | P95 (ms) | P99 (ms) |
| --- | ---: | ---: | ---: |
| 原实现 | 1.572 | 4.252 | 4.705 |
| 复用固定校园后段 | 1.561 | 4.088 | 4.630 |
| 街侧静态距离下界 | 1.557 | 3.741 | 4.321 |
| 联合 | 1.562 | 3.610 | 4.163 |

历史独立核验包含 588 个设定，346 条路线及 242 条拒判的输出在四组保持一致。联合方案服务 P95 降低约 15.1%，中位数变化很小。两张静态表共 478 项，单独建表平均约 0.82 ms。两轮本地 HTTP 测量的 P99 从 27.43、21.33 ms 上升到 28.34、23.91 ms。未证明公网端到端加速。街侧搜索参考 [Strasser 与 Zeitz 的静态距离势函数](https://publikationen.bibliothek.kit.edu/en/1000157387)，本项目在小图上使用反向 Dijkstra 计算下界，未复现论文完整加速结构。

## 复验方法

安装完成后在仓库根目录运行，建议每次使用新的输出目录。以下命令假定 Windows 和已安装的 Microsoft Edge。

```powershell
.\.venv\Scripts\python.exe -B restore.py
.\.venv\Scripts\python.exe -B -m unittest discover -s demo/engine -p "test_harvard*.py"
Push-Location demo/engine
..\..\.venv\Scripts\python.exe -B run_all_tests.py ../../baseline_run
Pop-Location
```

拉蒙特的独立回归会运行真实 YOLO。仅装轻量版时请跳过这一步，否则会收到 `MODEL_NOT_READY`。要执行这项回归，先用 Python 3.12 安装完整环境，再选一个新目录。

```powershell
py -3.12 setup_guide.py --full
.\.venv\Scripts\python.exe -B demo/check_lamont.py runs/lamont
```

先启动 `start-guide.cmd`，另开 PowerShell 运行以下两项。如服务改了端口，同步修改 `--port`。

```powershell
.\.venv\Scripts\python.exe -B demo/check_guide_integration.py --port 8926 --output runs/integration
.\.venv\Scripts\python.exe -B demo/check_guide_browser.py --port 8926 --output runs/browser
```

第一项检查 8 栋建筑的匹配、23 帧路线、6 篇公告和桌面及手机页面。第二项检查选门、绕行、换门、闭馆与恢复，保留截图。历史阶段的独立脚本可能需要额外的研究包输入，不属于上述启动和验收流程。

## 数据与故障排查

- 安装会从校方来源恢复六份校园数据、庭院步行连接和步道快照。安装后无需反复下载。若学校更新响应导致校验失败，应先复核几何和接驳，再更新清单。切勿跳过来源检查。
- 校方地图仅用于对应版本的空间关联。公告获取失败时保留不确定状态。演示期间可切换独立回放。
- 想运行本机检测，请安装完整环境。原模型单独在 U4/U5 无框仍然是有效推理结果。不同页面的候选生成、登记门和回放输入应分开理解。
- 本地会话、SQLite 状态、虚拟环境和受限原始素材不进 Git。分发时请保留 [NOTICE](NOTICE.md) 中的来源和使用条件。
